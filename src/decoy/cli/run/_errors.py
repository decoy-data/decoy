"""The catch-all error arm of `decoy run`: exception to exit code, text and output."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn, cast

import typer

from decoy import _mask_secret_guidance, _native_gate
from decoy._safe_messages import (
    FallbackText,
    fallback_text,
    message_of,
    store_text,
    token_text,
)
from decoy.cli import exit_codes as _exit_codes
from decoy.cli import gen
from decoy.cli.extras import (
    MissingExtraError,
    secret_refusal_text,
    translate_missing_extra,
    translate_ner_unavailable,
)
from decoy.cli.gate import PreRunCheckError, capacity_codes
from decoy.cli.io import (
    OUTPUT_DIR_UNUSABLE,
    LayoutError,
    TargetTableMissingError,
    blocked_run,
    post_scan_record,
)
from decoy.cli.run import _result
from decoy.cli.run._context import (
    EvidenceWriteRefusal,
    IntegrityWriteRefusal,
    RunContext,
    RunRefusal,
    parameter_fallback_text,
    select_disclosure,
)
from decoy.cli.run._deliver import shown_report
from decoy.cli.run._error_members import notify_member, reason_member
from decoy.cli.run._error_text import (
    failure_reason,
    registered_refusal,
    safe_error_text,
    typed,
)
from decoy.cli.run._notify import notify_end, resolve_reason
from decoy.cli.run._outputs import failure_output_members
from decoy.cli.run._pre_scan import block_written, pre_scan_record
from decoy.cli.run._value_free import is_out_of_memory, value_free_error
from decoy.cli.run._vault import VAULT_COMMIT_FAILED_HINT, _VaultWriteError
from decoy.operands import owned
from decoy.ui import checks as check_results
from decoy.ui.output import (
    ErrorContext,
    OutputMode,
    error_context,
    is_reason_code,
    print_traceback,
    rendered_context,
    typed_record,
)

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# The engine's capacity-refusal codes come from its registry (`capacity_codes()`); see
# docs/plans/2026-07-24-oom-checker-cli-v1.md R8 for why the match is narrow.

# The engine's code for a `unique` generate column or pair that the data cannot satisfy.
UNIQUENESS_IMPOSSIBLE_CODE = "uniqueness_impossible"


def config_caused_generation_codes() -> frozenset[str]:
    """Run-time generation failures the config causes, so they exit 1 like the validate-time checks.

    Other GenerationError codes (dtype_unsafe, timezone_naive_datetime) stay runtime errors. The
    engine import is lazy to keep it off the help path.
    """
    from decoy_engine import reasons

    return frozenset(
        {UNIQUENESS_IMPOSSIBLE_CODE, str(reasons.runtime.GENERATE_FORMULA_EVALUATION_FAILED)}
    )


_CAPACITY_HINT = fallback_text(
    "this job needs more memory than this host has; use a larger tier or reduce the job."
)


def _next_step(exc: BaseException) -> SafeText | None:
    """The hint of a refusal the engine can only make once it has the values, else None.

    An aggregate over a column it cannot calculate with is judged on the generated values, so
    `validate` passes the pipeline and the run refuses it."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    code = getattr(exc, "code", None)
    if code == reasons.plan.DERIVED_AGGREGATE_NEEDS_TYPE:
        return SafeText.const(
            "give the source column numbers: a number generator such as sequence, or "
            "`output_type: int` or `decimal(n)`. `min` and `max` also take dates, and `count` "
            "takes every column."
        )
    if code == reasons.plan.DERIVED_AGGREGATE_TOTAL_OUT_OF_RANGE:
        return SafeText.const("a whole-number sum must fit 64 bits. Give it smaller values to add.")
    return None


_VERBOSE_HINT = fallback_text("rerun with --verbose for the full traceback.")


class OutDirUsageError(LayoutError):
    """`--out-dir` names something that cannot be a run's output directory.

    Always the registry's fixed `layout.output_dir_unusable` text: the caller's wording and
    the path are dropped, so nothing about the directory reaches the message.
    """

    def __init__(self, _detail: str = "") -> None:
        error = OUTPUT_DIR_UNUSABLE.error()
        super().__init__(error.code, error.message)
        store_text(self, message_of(error))


def _failed_checks(ctx: RunContext, exc: Exception) -> ErrorContext | None:
    """The `validation` record of a run a validator stopped, shown on stderr in human mode.

    The report rides on the engine's `ValidatorFailedError`; it holds names, counts and codes.
    """
    from decoy_engine import reasons
    from decoy_engine.errors import ValidatorFailedError
    from decoy_engine.validators import unchecked_named_columns

    if not isinstance(exc, ValidatorFailedError):
        return None
    unchecked = unchecked_named_columns(ctx.config_dict, exc.report)
    record = check_results.member_record_from_report(
        exc.report,
        [(s.table, s.column, s.code) for s in unchecked],
        str(reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED),
    )
    if record is not None and ctx.state.mode is OutputMode.default:
        # The typed record, rendered by the error sink's own rule: the terminal shows the same
        # restricted fields the `--json` error carries, not the producer's plain values.
        shown = rendered_context(error_context(validation=typed_record(record)))
        checks = cast("dict[str, Any]", shown["validation"])
        out = ctx.state.err_console
        out.print(f"Checks  {check_results.summary(checks)}", markup=False, highlight=False)
        for line in check_results.detail_lines(checks):
            out.print(line, markup=False, highlight=False)
    return record


def fail(ctx: RunContext, exc: Exception) -> NoReturn:
    """Map `exc` to an exit code, notify, print the error and exit. Called inside the
    `except` block so the exit keeps the exception as its context.

    The exit is `exit_code_for(exc)` (through `run_category_for`) and the output is the one
    error emitter, `_result.finish_error`.
    """
    # Imported lazily to keep the engine import off the help path.
    from decoy_engine import GenerationError, PostScanBlockedError, VaultError, reasons

    # A source-read failure can quote a cell or source bytes, in its text and in its cause chain.
    # It is replaced before any traceback or envelope is built; the replacement is a fresh error
    # of the same coded refusal, so its chain is empty and no traceback is printed for it.
    replacement = value_free_error(exc)
    if replacement is not None:
        exc = replacement
    # The reason comes from the exception as raised, before the rewrites below.
    engine_exc = exc

    # CLI install DX (2026-09-25): a pipeline step that lazily imports an
    # optional dependency (boto3/google-cloud-storage for a cloud
    # source/target, spacy for NER, etc.) raises ImportError when the
    # matching decoy-cli extra isn't installed. Translate that into the
    # exact install line instead of a raw traceback. An ImportError for
    # anything NOT a known optional extra is left as-is (stays classified
    # EXIT_RUNTIME below -- that is a real defect, not a missing extra).
    if isinstance(exc, ImportError):
        _missing_extra = translate_missing_extra(exc)
        if _missing_extra is not None:
            exc = _missing_extra

    # CLI install DX (2026-09-25): the engine's own NerUnavailableError
    # (text_mask/text_redact `ner`) already fails closed for a missing
    # spaCy install; rewrite it to point at decoy-cli's own `[ner]`
    # extra instead of `decoy-engine[ner]` (see translate_ner_unavailable
    # docstring for why only the "spaCy absent" case is rewritten).
    _translated_ner = translate_ner_unavailable(exc)
    if _translated_ner is not None:
        exc = _translated_ner

    from decoy_engine import MaskSecretError as _MaskSecretError

    _mask_secret_error_types: tuple = (_MaskSecretError,)

    # The category names the failure; the exit integer comes from `RUN_EXIT_MAP`, through the
    # one exception-to-exit owner. A blocking post-scan finding has no category (exit 4).
    category = _exit_codes.run_category_for(exc)
    pre_run = isinstance(exc, PreRunCheckError)
    is_capacity = category == "capacity"
    # A coded capacity refusal (an engine error or a generate budget) keeps its code. A bare
    # `MemoryError` has no code and often no text: fixed text instead of an empty `error: `.
    capacity_code: str | None = None
    if is_capacity and not pre_run:
        candidate = getattr(exc, "code", None)
        if isinstance(candidate, str) and candidate in capacity_codes():
            capacity_code = candidate
    out_of_memory = is_capacity and not pre_run and is_out_of_memory(exc)

    # One document and one exit integer for the run, from the one builder.
    failure = failure_reason(exc, engine_exc)
    record = failure.record
    verdict = _exit_codes.is_blocking_verdict(exc)
    # Chosen on error entry, before the blocked-report handling below and before any output.
    disclosure = select_disclosure(failed=True, blocking_failed=verdict)
    # Sent before the document is built, so the document can say what was not delivered.
    ended = _exit_codes.run_exit_code(category, blocking_failed=verdict)
    ctx.notify_results = notify_end(ctx, ended, disclosure, error=engine_exc)
    document = _result.build(
        ctx,
        disclosure=disclosure,
        category=category,
        reason=record,
        error_class=type(exc).__name__,
        blocking_failed=verdict,
        vault_failed=isinstance(exc, _VaultWriteError),
        blocked=exc if isinstance(exc, PostScanBlockedError) and block_written(ctx) else None,
    )
    # CLI QA fix (2026-06-02, F8): engine exceptions can quote source-row content verbatim
    # (pandas / pyarrow). `safe_error_text` keeps only text the producer fixes.
    error_text = safe_error_text(
        exc, failure, capacity_code=capacity_code, out_of_memory=out_of_memory
    )
    blocked_code: str | None = None
    blocked_scan: ErrorContext | None = None
    if isinstance(exc, PostScanBlockedError):  # writes the report; the text is the fixed summary
        sink = ctx._sink
        side = None  # only a run folder keeps the verdict beside itself; a fixed one has the file
        if sink is not None and sink.mode == "strict" and sink.kind.value == "run_folder":
            side = sink.publish_blocked_report
        error_text, blocked_code, blocked_scan = blocked_run(
            ctx.state,
            exc,
            ctx._post_scan_file,
            ctx.config_sha256,
            side=side,
            publish=ctx.sample is None,
        )
    keyed_refusal = _mask_secret_guidance.is_keyed_secret_refusal(exc)
    if isinstance(exc, _mask_secret_error_types):
        # Constant text by code; the engine message never reaches the terminal or --json.
        error_text = secret_refusal_text(
            exc, _mask_secret_guidance.RUN, getattr(ctx, "config_dict", None)
        )

    # A preview shrinks the tables; a bound it can no longer meet is fixed by a larger --rows.
    raise_rows_hint = (
        ctx.rows is not None
        and isinstance(exc, GenerationError)
        and exc.code == UNIQUENESS_IMPOSSIBLE_CODE
    )
    remove_vault_hint = (
        isinstance(engine_exc, VaultError)
        and engine_exc.code == reasons.runtime.VAULT_COMMIT_FAILED
    )

    # One hint per error: the specific one wins over "rerun with --verbose".
    hint: SafeText | FallbackText | None
    if raise_rows_hint:
        hint = gen.RAISE_ROWS_HINT
    elif remove_vault_hint:
        hint = VAULT_COMMIT_FAILED_HINT
    elif capacity_code is not None or out_of_memory:
        hint = _CAPACITY_HINT
    elif pre_run or keyed_refusal or verdict:
        hint = None  # the refusal or verdict says it all; a verdict is not a crash
    else:
        hint = _next_step(exc) or _VERBOSE_HINT

    # The one code of the envelope: the refusal's, the post-scan reason, the capacity code or
    # the native gate's. Only a valid reason code is promoted; `emit_error` would refuse the rest.
    code: str | None = None
    if isinstance(exc, PreRunCheckError):
        code = exc.code
    elif isinstance(exc, PostScanBlockedError):
        code = blocked_code
    elif verdict:  # a pre-scan block: its own code, a fixed summary as the text
        code = exc.code  # type: ignore[attr-defined]
    elif capacity_code is not None:
        code = capacity_code
    elif isinstance(exc, _native_gate.NativeGateError | TargetTableMissingError):
        code = exc.code
    if not is_reason_code(code):
        code = None

    context = _mode_member(ctx)
    failed_checks = _failed_checks(ctx, engine_exc)
    if ctx.state.mode is OutputMode.json:
        # Only what the publication ledger holds: files a writer finished, and their folder.
        if ctx.layout is not None:
            ctx.layout.abandon()
        context.update(failure_output_members(ctx))
        if blocked_scan is not None:
            context["error_kind"] = token_text(owned("post_scan_blocked"))
            context["post_scan"] = typed_record(blocked_scan)
        if ctx._pre_scan is not None:
            context["pre_scan"] = typed_record(pre_scan_record(ctx._pre_scan))
        if isinstance(exc, PreRunCheckError):
            context.update(exc.context_members())
        elif is_capacity:
            context["error_kind"] = token_text(owned("capacity"))
        elif isinstance(exc, _native_gate.NativeGateError):
            context["error_kind"] = token_text(owned("native"))
        elif isinstance(exc, MissingExtraError):
            # A machine-detectable field, not just the `[missing_extra]`-prefixed message text.
            context["error_kind"] = token_text(owned("missing_extra"))
            context["extra"] = token_text(owned(exc.extra))
        if failed_checks is not None:
            context["validation"] = typed_record(failed_checks)
        if record is not None:
            context["reason"] = reason_member(record)
        if ctx.notify_channels:
            context["notify"] = notify_member(ctx.notify_results)
    # The terminal reads `error: capacity: <text>`; the JSON `error` has no label. A refusal or a
    # blocked run keeps its plain `error: <text>` line: its code is a machine member.
    human_line: _result.HumanLine | None = None
    if is_capacity:
        human_line = _result.HumanLine(_capacity_line(error_text))
    elif isinstance(exc, PreRunCheckError) and code is None and exc.summary_code:
        human_line = _result.HumanLine(_coded_line(error_text, exc.summary_code))
    elif pre_run or verdict:
        human_line = _result.HumanLine(error_text)
    _result.finish_error(
        ctx,
        document,
        error_text,
        code=code,
        hint=hint,
        context=context,
        human_line=human_line,
        document_code=_own_code(exc),
        then=(lambda: print_traceback(ctx.state))
        if ctx.state.verbose and replacement is None
        else None,
    )
    raise AssertionError("a failed run has a non-zero exit code")  # pragma: no cover


def _own_code(exc: Exception) -> str | None:
    """The code of the first finding, else the one an error of Decoy or its engine carries. It
    goes to the document only: the terminal line stays as it was."""
    own = getattr(exc, "summary_code", None) or getattr(exc, "code", None)
    ours = type(exc).__module__.startswith("decoy")
    return own if ours and is_reason_code(own) else None


def _capacity_line(error_text: SafeText | FallbackText) -> SafeText | FallbackText:
    """`capacity: <text>`. A fixed engine-free sentence has no typed form to label, so it stays."""
    from decoy_engine.safe_output import SafeText

    if isinstance(error_text, str):  # a FallbackText: a plain sentence with no typed form
        return error_text
    return typed(SafeText.literal_template("capacity: {text}", texts={"text": error_text}))


def _coded_line(error_text: SafeText | FallbackText, code: str) -> SafeText | FallbackText:
    """`[code] <text>`, the form every other command's error line has."""
    from decoy_engine.safe_output import SafeText

    if isinstance(error_text, str):  # a FallbackText, as in `_capacity_line`
        return error_text
    return typed(
        SafeText.literal_template(
            "[{code}] {text}", texts={"code": token_text(code), "text": error_text}
        )
    )


def _early(ctx: RunContext) -> bool:
    """Whether the run stopped before the engine phase began (no collector yet)."""
    return ctx._collector is None


def _inside_run(ctx: RunContext) -> ErrorContext:
    """The legacy members of a run that ends after the engine phase began, outside the error
    arm: the same base as `fail`, with the files the run had already published."""
    members = _mode_member(ctx)
    members.update(failure_output_members(ctx))
    # A report that went live before the failure is named whatever the target receipts say.
    published = shown_report(ctx)
    if published is not None and ctx._post_scan is not None:
        members["post_scan"] = typed_record(
            post_scan_record(ctx._post_scan, published, restricted=True)
        )
    return members


def _mode_member(ctx: RunContext) -> ErrorContext:
    """The `mode` member: the config kind the run's own reader set (`mask` or `generate`)."""
    return error_context(mode=token_text(owned(ctx.yaml_mode)))


def refused(ctx: RunContext, refusal: RunRefusal) -> NoReturn:
    """End the run for a typed CLI refusal: print it, write the envelope and exit.

    The exit is the document's: 1 for a usage refusal, 3 for the evidence write. A refusal
    names flags and codes only, so its text goes to the terminal and the envelope as is.
    """
    disclosure = select_disclosure(failed=True, blocking_failed=False)
    resolve_reason(ctx, refusal)  # the trace reads it, also for a refusal that notifies nobody
    # A refusal of a run that had started (exit 3) is a failed run, and is notified as one.
    notified = False
    if refusal.category == "runtime":
        ended = _exit_codes.run_exit_code(refusal.category)
        ctx.notify_results = notify_end(ctx, ended, disclosure, error=refusal)
        notified = bool(ctx.notify_channels)
    document = _result.build(
        ctx,
        disclosure=disclosure,
        category=refusal.category,
        reason=registered_refusal(refusal),
        error_class=type(refusal).__name__,
        early=_early(ctx),
    )
    if isinstance(refusal, (EvidenceWriteRefusal, IntegrityWriteRefusal)):
        # The outputs are already written, so the error shows in every mode, `--quiet` included.
        context = _inside_run(ctx)
        if notified:
            context["notify"] = notify_member(ctx.notify_results)
        _result.finish_error(
            ctx,
            document,
            refusal.text,
            code=refusal.code,
            context=context,
            stderr_line=True,
        )
    _result.finish_error(
        ctx,
        document,
        refusal.text,
        code=refusal.code,
        context=error_context(notify=notify_member(ctx.notify_results)) if notified else None,
    )
    raise AssertionError("a refusal has a non-zero exit code")  # pragma: no cover


def bad_parameter(ctx: RunContext, exc: typer.BadParameter) -> NoReturn:
    """End the run for a `--master-key` or `--key-label` refusal: one document, exit 2.

    Click no longer prints this error, so the run result is the only output. The text is the
    typed text the refusal was raised with (a flag and a rule, never the value given).
    """
    document = _result.build(
        ctx,
        disclosure=select_disclosure(failed=True, blocking_failed=False),
        category="parameter",
        error_class=type(exc).__name__,
        early=True,
    )
    _result.finish_error(
        ctx,
        document,
        message_of(exc) or typed(parameter_fallback_text()),
    )
    raise AssertionError("a refused parameter has a non-zero exit code")  # pragma: no cover


def interrupted(ctx: RunContext) -> None:
    """Write the envelope for Ctrl-C. Returns, and the caller re-raises the interrupt, so the
    process ends as it did before; the document carries the same exit (`run_cancelled`)."""
    from decoy_engine.safe_output import SafeText

    record = failure_reason(KeyboardInterrupt(), KeyboardInterrupt()).record
    early = _early(ctx)
    disclosure = select_disclosure(failed=True, blocking_failed=False)
    # Sent before the document is built, as for a failed run.
    stopped = _exit_codes.interrupted_exit()
    ctx.notify_results = notify_end(ctx, stopped, disclosure, error=KeyboardInterrupt())
    document = _result.build(
        ctx,
        disclosure=disclosure,
        category="cancelled",
        reason=record,
        error_class="KeyboardInterrupt",
        early=early,
    )
    context = error_context()
    if record is not None:
        context["reason"] = reason_member(record)
    if getattr(ctx, "notify_channels", None):
        context["notify"] = notify_member(ctx.notify_results)
    _result.report_error(
        ctx, document, typed(SafeText.const("interrupted")), context=context, human=False
    )
