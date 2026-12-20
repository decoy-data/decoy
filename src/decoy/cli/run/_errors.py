"""The catch-all error arm of `decoy run`: exception to exit code, text and output."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, NoReturn

import typer

from decoy import _mask_secret_guidance, _native_gate, operands
from decoy._atomic import AtomicWriteError
from decoy._safe_messages import (
    FallbackText,
    atomic_write_text,
    carries_message,
    checked,
    coded,
    coded_failure,
    engine_record,
    engine_summary,
    fallback_text,
    label_of,
    message_of,
    store_text,
    token_text,
)
from decoy._safe_slots import token_slot
from decoy.cli import exit_codes as _exit_codes
from decoy.cli import gen
from decoy.cli.extras import (
    MissingExtraError,
    refusal_guidance,
    secret_refusal_text,
    translate_missing_extra,
    translate_ner_unavailable,
)
from decoy.cli.gate import ERROR_TEXT_CAP, PreRunCheckError, capacity_codes
from decoy.cli.io import OUTPUT_DIR_UNUSABLE, LayoutError, TargetTableMissingError, blocked_run
from decoy.cli.run import _result
from decoy.cli.run._context import (
    DeliveryRefusal,
    EvidenceWriteRefusal,
    IntegrityWriteRefusal,
    RunContext,
    RunRefusal,
    parameter_fallback_text,
    report_location,
    select_disclosure,
)
from decoy.cli.run._error_members import (
    blocked_members,
    notify_member,
    pre_scan_failure_member,
    reason_member,
    validation_member,
)
from decoy.cli.run._notify import _dispatch_run_notifications
from decoy.cli.run._pre_scan import pre_scan_member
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


def _engine_family(exc_type: type) -> bool:
    """Whether the engine's reason adapter trusts this exception class.

    Reads only the families already imported: a live exception's class is always in an imported
    module, and a failure path must not import another family (a native library can fail to
    load) while it reports the original failure.
    """
    from decoy_engine.reason_adapter import loaded_families

    return issubclass(exc_type, tuple(loaded_families()))


def _cli_refusal_types() -> tuple[type, ...]:
    """Refusals the CLI raises itself, so the engine has no reason for them.

    The exit-1 types that are not engine families, plus the vault write failure (exit 3) and
    the gate refusal (exit 1 or 5) and the evidence write refusal (exit 3).
    """
    owned = tuple(t for t in _exit_codes.usage_error_types() if not _engine_family(t))
    return (
        *owned,
        _VaultWriteError,
        PreRunCheckError,
        DeliveryRefusal,
        EvidenceWriteRefusal,
        IntegrityWriteRefusal,
        TargetTableMissingError,
    )


class _Failure(NamedTuple):
    """What the reason registry says about a run failure."""

    record: Any
    """The engine's `ReasonRecord`, or None when the CLI owns the refusal."""
    fixed_text: bool
    """`str(exc)` is authored by the CLI or a registry, so it holds no data value."""
    summary: SafeText | None
    """`<code>: <registry summary>` when the engine registered the exception's own code."""


def _failure_reason(exc: Exception, engine_exc: Exception) -> _Failure:
    """The engine's `ReasonRecord` for the failure and what text `exc` may show.

    `engine_exc` is the exception as the engine raised it, before the missing-extra and NER
    rewrites, so a rewrite keeps the engine's record. Every answer reads the engine's reason
    registry, so all are computed here only: any error in that read drops the reason, treats
    the text as free text (it falls back to the type name) and never changes the exit.
    """
    fixed_text = False
    try:
        fixed_text = isinstance(exc, _fixed_text_types())
        if not _engine_family(type(engine_exc)) and isinstance(exc, _cli_refusal_types()):
            return _Failure(None, fixed_text, None)
        record = engine_record(engine_exc)
        summary = None
        if exc is engine_exc and getattr(exc, "code", None) == record.code:
            # The engine's own wording can quote a cell (pyarrow cast errors do), so only the
            # registry summary of the code shows.
            summary = _coded_summary(record.namespace, record.code)
        return _Failure(record, fixed_text, summary)
    except Exception:
        return _Failure(None, fixed_text, None)


def _coded_summary(namespace: str, code: str) -> SafeText | None:
    """`<code>: <registry summary>` as typed text, or `None` when the catalog has no summary."""
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    text = safe_reason_summary(namespace, code)
    if text is None:
        return None
    return _typed(
        SafeText.literal_template(
            "{code}: {summary}", names={"code": token_slot(_plain(code))}, texts={"summary": text}
        )
    )


def _plain(code: str) -> str:
    """An exact `str` of a registry code. The engine's `ReasonCode` is a `str` subclass, and
    `token_slot` takes an exact `str` only."""
    return "".join(code)


def _typed(value: object) -> SafeText:
    """`value` as an exact `SafeText`; anything else is a sink miss (label in production)."""
    return checked(value, site="run.error_text")


def _clipped(text: SafeText) -> SafeText:
    return _typed(text.clipped(ERROR_TEXT_CAP))


def _engine_text(exc: Exception) -> SafeText | None:
    """The registry summary of an engine error's own code, else `None`.

    The decision is `engine_summary`; this keeps the family check, so a class outside the
    engine's families never gets a summary. The renderer never reads `str(exc)`.
    """
    from decoy_engine import DecoyError

    try:
        if not (isinstance(exc, DecoyError) or _engine_family(type(exc))):
            return None
        return engine_summary(exc)
    except (AttributeError, ImportError, LookupError, RuntimeError, TypeError, ValueError):
        return None  # the text is a nicety; the label row below always works


def _fixed_text_types() -> tuple[type, ...]:
    """Exceptions whose text the CLI or its registries author, so it holds no data value.

    The CLI's own refusals (`_cli_refusal_types`), the config file error and the
    missing-extra install line. An engine exception is not here: its text shows only when it is
    the registry summary of its own registered code (see `_failure_reason`).
    """
    from decoy._config_file import ConfigFileError

    return (*_cli_refusal_types(), ConfigFileError, MissingExtraError)


def _safe_error_text(
    exc: Exception, failure: _Failure, *, capacity_code: str | None, out_of_memory: bool
) -> SafeText | FallbackText:
    """The run error text for `exc`: typed text, or the fixed sentence a CLI class was raised with.

    `str(exc)` of an arbitrary exception can quote a source cell (pandas, pyarrow, a formula), and
    this text reaches the terminal in every mode, the `--json` document and the first-finding
    summary. A specific message is kept only when its producer supplies typed text: the text a
    CLI class was raised with, a file-write description, the registry summary of an engine
    error's own code, or the engine's typed text. The config file error and a missing extra are
    typed in `refusal_guidance`; a layout error with no stored text shows `<code>: <label>`.
    Everything else reads `run failed (<label>).`.
    """
    from decoy_engine.safe_output import SafeText

    if out_of_memory:
        return _typed(SafeText.const("the run ran out of memory."))
    if capacity_code is not None:
        # The engine's own message is dropped: it quotes sizes and host figures.
        return _typed(
            SafeText.literal_template(
                "the job needs more memory than this host has ({code}).",
                names={"code": token_slot(_plain(capacity_code))},
            )
        )
    if carries_message(exc) and (typed := message_of(exc)) is not None:
        # A layout refusal shows `<code>: <message>`; the class keeps the message alone.
        return _clipped(coded(exc.code, typed) if isinstance(exc, LayoutError) else typed)
    elif isinstance(exc, AtomicWriteError):
        return _clipped(atomic_write_text(exc.code, exc.errno))
    elif isinstance(exc, LayoutError):
        return _clipped(coded_failure(exc))
    elif failure.fixed_text and (guidance := refusal_guidance(exc)) is not None:
        return guidance
    elif failure.summary is not None:
        return _clipped(failure.summary)
    else:
        engine_text = _engine_text(exc)
        if engine_text is not None:
            return _clipped(engine_text)
    return _typed(
        SafeText.literal_template("run failed ({label}).", texts={"label": label_of(exc)})
    )


def _failed_checks(ctx: RunContext, exc: Exception) -> dict[str, Any] | None:
    """The `validation` member of a run a validator stopped, shown on stderr in human mode.

    The report rides on the engine's `ValidatorFailedError`; it holds names, counts and codes.
    """
    from decoy_engine import reasons
    from decoy_engine.errors import ValidatorFailedError
    from decoy_engine.validators import unchecked_named_columns

    if not isinstance(exc, ValidatorFailedError):
        return None
    unchecked = unchecked_named_columns(ctx.config_dict, exc.report)
    checks = check_results.member_from_report(
        exc.report,
        [(s.table, s.column, s.code) for s in unchecked],
        str(reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED),
    )
    if checks is not None and ctx.state.mode is OutputMode.default:
        out = ctx.state.err_console
        out.print(f"Checks  {check_results.summary(checks)}", markup=False, highlight=False)
        for line in check_results.detail_lines(checks):
            out.print(line, markup=False, highlight=False)
    return checks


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
    failure = _failure_reason(exc, engine_exc)
    record = failure.record
    verdict = _exit_codes.is_blocking_verdict(exc)
    # Chosen on error entry, before the blocked-report handling below and before any output.
    disclosure = select_disclosure(failed=True, blocking_failed=verdict)
    document = _result.build(
        ctx,
        disclosure=disclosure,
        category=category,
        reason=record,
        error_class=type(exc).__name__,
        blocking_failed=verdict,
        vault_failed=isinstance(exc, _VaultWriteError),
        blocked=exc
        if isinstance(exc, PostScanBlockedError) and ctx._pre_scan is not None
        else None,
    )
    # CLI QA fix (2026-06-02, F8): engine exceptions can quote source-row content verbatim
    # (pandas / pyarrow). `_safe_error_text` keeps only text the producer fixes.
    error_text = _safe_error_text(
        exc, failure, capacity_code=capacity_code, out_of_memory=out_of_memory
    )
    blocked: dict[str, Any] = {}
    if isinstance(exc, PostScanBlockedError):  # writes the report; the text is the fixed summary
        sink = ctx._sink
        side = None  # only a run folder keeps the verdict beside itself; a fixed one has the file
        if sink is not None and sink.mode == "strict" and sink.kind.value == "run_folder":
            side = sink.publish_blocked_report
        error_text, blocked = blocked_run(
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

    # PII egress guard (dennis sprint-5 BLOCKER): the raw engine error
    # can quote source-row cell values verbatim (see the comment above),
    # so it MUST NOT ride into an outbound notification, which is POSTed
    # to a third-party webhook / Slack / email. Only the exception TYPE
    # name goes on the wire. Redaction by construction, mirroring the
    # platform's facts-only alert rule (dispatcher.py:137-142).
    ctx.notify_results = _dispatch_run_notifications(
        ctx.notify_channels,
        notify_on=ctx.notify_on.value,
        status="failure",
        disclosure=disclosure,
        config_path=None,
        row_count=None,
        started_at=ctx._run_started_at,
        finished_at=datetime.now(timezone.utc),
        error_summary=label_of(exc),
        state=ctx.state,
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
        hint = _VERBOSE_HINT

    # The one code of the envelope: the refusal's, the post-scan reason, the capacity code or
    # the native gate's. Only a valid reason code is promoted; `emit_error` would refuse the rest.
    code: str | None = None
    if isinstance(exc, PreRunCheckError):
        code = exc.code
    elif isinstance(exc, PostScanBlockedError):
        code = blocked.pop("code", None)
    elif verdict:  # a pre-scan block: its own code, a fixed summary as the text
        code = exc.code  # type: ignore[attr-defined]
    elif capacity_code is not None:
        code = capacity_code
    elif isinstance(exc, _native_gate.NativeGateError):
        code = exc.code
    elif isinstance(exc, TargetTableMissingError):
        code = exc.code
    if not is_reason_code(code):
        code = None

    context = _mode_member(ctx)
    failed_checks = _failed_checks(ctx, engine_exc)
    if ctx.state.mode is OutputMode.json:
        # Only what the publication ledger holds: files a writer finished, and their folder.
        if ctx.layout is not None:
            ctx.layout.abandon()
        context.update(ctx.failure_output_members())
        if isinstance(exc, PostScanBlockedError):
            context.update(blocked_members(blocked, _blocked_report_location(ctx, blocked)))
        if ctx._pre_scan is not None:
            context["pre_scan"] = pre_scan_failure_member(pre_scan_member(ctx._pre_scan))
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
            context["validation"] = validation_member(failed_checks)
        if record is not None:
            context["reason"] = reason_member(record)
        if ctx.notify_channels:
            context["notify"] = notify_member(ctx.notify_results)
    # The terminal reads `error: capacity: <text>`; the JSON `error` has no label. A refusal or a
    # blocked run keeps its plain `error: <text>` line: its code is a machine member.
    human_line: _result.HumanLine | None = None
    if is_capacity:
        human_line = _result.HumanLine(_capacity_line(error_text))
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
        then=(lambda: print_traceback(ctx.state))
        if ctx.state.verbose and replacement is None
        else None,
    )
    raise AssertionError("a failed run has a non-zero exit code")  # pragma: no cover


def _blocked_report_location(
    ctx: RunContext, blocked: dict[str, Any]
) -> operands.PublicLocation | None:
    """The lookup of the report a post-scan block published, or None when none was written."""
    post = blocked.get("post_scan")
    written = post.get("report") if isinstance(post, dict) else None
    return None if written is None else report_location(ctx, Path(written))


def _capacity_line(error_text: SafeText | FallbackText) -> SafeText | FallbackText:
    """`capacity: <text>`. A fixed engine-free sentence has no typed form to label, so it stays."""
    from decoy_engine.safe_output import SafeText

    if isinstance(error_text, str):  # a FallbackText: a plain sentence with no typed form
        return error_text
    return _typed(SafeText.literal_template("capacity: {text}", texts={"text": error_text}))


def _early(ctx: RunContext) -> bool:
    """Whether the run stopped before the engine phase began (no collector yet)."""
    return ctx._collector is None


def _inside_run(ctx: RunContext) -> ErrorContext:
    """The legacy members of a run that ends after the engine phase began, outside the error
    arm: the same base as `fail`, with the files the run had already published."""
    members = _mode_member(ctx)
    members.update(ctx.failure_output_members())
    return members


def _mode_member(ctx: RunContext) -> ErrorContext:
    """The `mode` member: the config kind the run's own reader set (`mask` or `generate`)."""
    return error_context(mode=token_text(owned(ctx.yaml_mode)))


def refused(ctx: RunContext, refusal: RunRefusal) -> NoReturn:
    """End the run for a typed CLI refusal: print it, write the envelope and exit.

    The exit is the document's: 1 for a usage refusal, 3 for the evidence write. A refusal
    names flags and codes only, so its text goes to the terminal and the envelope as is.
    """
    document = _result.build(
        ctx,
        disclosure=select_disclosure(failed=True, blocking_failed=False),
        category=refusal.category,
        error_class=type(refusal).__name__,
        early=_early(ctx),
    )
    if isinstance(refusal, (EvidenceWriteRefusal, IntegrityWriteRefusal)):
        # The outputs are already written, so the error shows in every mode, `--quiet` included.
        _result.finish_error(
            ctx,
            document,
            refusal.text,
            code=refusal.code,
            context=_inside_run(ctx),
            stderr_line=True,
        )
    # A refusal with no code was silent under `--quiet`; one with a code was not.
    silent = ctx.state.mode is OutputMode.quiet and refusal.code is None
    _result.finish_error(
        ctx,
        document,
        refusal.text,
        code=refusal.code,
        human=not silent,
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
        message_of(exc) or _typed(parameter_fallback_text()),
    )
    raise AssertionError("a refused parameter has a non-zero exit code")  # pragma: no cover


def interrupted(ctx: RunContext) -> None:
    """Write the envelope for Ctrl-C. Returns, and the caller re-raises the interrupt, so the
    process ends as it did before; the document carries the same exit (`run_cancelled`)."""
    from decoy_engine.safe_output import SafeText

    record = _failure_reason(KeyboardInterrupt(), KeyboardInterrupt()).record
    early = _early(ctx)
    document = _result.build(
        ctx,
        disclosure=select_disclosure(failed=True, blocking_failed=False),
        category="cancelled",
        reason=record,
        error_class="KeyboardInterrupt",
        early=early,
    )
    context = error_context()
    if record is not None:
        context["reason"] = reason_member(record)
    _result.report_error(
        ctx, document, _typed(SafeText.const("interrupted")), context=context, human=False
    )
