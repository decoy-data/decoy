"""The one builder of the run result document of a `decoy run` (RESULT C-DOC1).

The run's facts live on `RunContext`: the engine's `ExecutionResult`, the progress collector, the
publication ledger and the config. This module turns them into the document, and into the exit
integer the document carries, in one place. `_errors` and `_render` call it with the category and
the reason; neither builds a document, a delivery fact or a status of its own.

A build that raises is a defect in the document, never in the run: the run keeps its exit code
(read from the same `RUN_EXIT_MAP` through the engine's `derive_outcome`), the `--json` envelope
loses its `result` member and `result_status` says why. Only value-free facts go in: table names
pass the engine's name check, outputs are run-relative, no message and no path of the caller.

Named limit: a `--chunked` run emits no progress events, so its tables carry no row counts.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

import typer

from decoy._safe_messages import FallbackText, checked_for_sink
from decoy._version import __version__ as _cli_version
from decoy.cli import exit_codes
from decoy.cli.exit_codes import run_exit_code
from decoy.cli.io import declared_format
from decoy.cli.run._context import (
    Disclosure,
    RunContext,
    shown_published,
    with_cleanup,
)
from decoy.cli.run._error_members import with_notify_warnings
from decoy.cli.run._outputs import (
    output_ref,
    output_withheld,
    seed_warnings,
    set_aside_line,
    set_aside_warnings,
    with_set_aside_counts,
)
from decoy.cli.run._result_file import Document, write_file
from decoy.ui.output import (
    ErrorContext,
    OutputMode,
    ResultStatus,
    VerifiedPayload,
    VerifiedResult,
    emit_error,
    emit_json,
    is_reason_code,
    verified_payload,
    verified_result,
)
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.cli.io import DeliverySink
    from decoy.cli.library import StoreOutcome


class _Blocking(Protocol):
    @property
    def blocking(self) -> bool: ...


class PostScanBlock(Protocol):
    """What this module reads of the engine's `PostScanBlockedError`."""

    report: dict[str, Any]

    @property
    def verdict(self) -> _Blocking: ...


class _Checked(Protocol):
    checks: tuple[Any, ...]

    def model_copy(self: "_D", *, update: dict[str, object]) -> "_D": ...


_D = TypeVar("_D", bound=_Checked)

_BUILT = ResultStatus("built", "not_requested", None)
_FAILED = ResultStatus("failed", "not_requested", "run_result_build_failed")
_NOT_BUILT = ResultStatus("not_built", "not_requested", None)


def collect(ctx: RunContext) -> Callable[[Any], None]:
    """Start the run's collector and return the consumer to put on the progress sink."""
    from decoy_engine.run_result import RunResultCollector

    ctx._collector = RunResultCollector()
    return ctx._collector.on_event


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _entry(ctx: RunContext, name: str, targets: dict, sink: DeliverySink | None = None) -> Any:
    from decoy_engine import TableDelivery

    if sink is not None and output_withheld(ctx):
        from decoy_engine import ReasonRecord, reasons

        record = ReasonRecord.for_reason(reasons.decoy.DELIVERY_WITHHELD)
        return TableDelivery(
            state="withheld",
            format=declared_format(targets.get(name)),
            output=None,
            reason=record.to_payload(),
            dropped_because=None,
        )
    published = ctx._published.get(name)
    if published is None:
        return TableDelivery(
            state="none", format=None, output=None, reason=None, dropped_because=None
        )
    spec = targets.get(name)
    fmt = declared_format(spec)
    try:
        return TableDelivery(
            state="delivered",
            format=fmt,
            output=output_ref(ctx, published) if name in shown_published(ctx) else None,
            reason=None,
            dropped_because=None,
        )
    except ValueError:
        # An output name the document may not carry: delivered, with no file shown.
        return TableDelivery(
            state="delivered", format=fmt, output=None, reason=None, dropped_because=None
        )


def delivery_facts(ctx: RunContext, config: dict, *, vault_failed: bool) -> Any:
    """The one provider of delivery facts. Before DELIV a table is delivered when the publication
    ledger holds its file, and not otherwise; a preview and a config with no target say nothing."""
    from decoy_engine import classify_table_kinds
    from decoy_engine.run_result import DeliveryFacts

    targets = config.get("targets")
    targets = targets if isinstance(targets, dict) else {}
    declared = classify_table_kinds(config)
    names = [name for name in targets if name in declared]
    if ctx.rows is not None or not names:
        return DeliveryFacts.not_applicable()
    writer = getattr(ctx, "vault_writer", None)
    sink = getattr(ctx, "_sink", None)
    if writer is None:
        vault = "not_used"
    elif vault_failed:
        vault = "failed"
    elif sink is not None:
        vault = sink.vault  # the sink's own record, not a look at the file system
    else:  # no sink: a caller that never opened one (until C4)
        vault = "committed" if Path(ctx.vault).exists() else "not_used"
    mode = "in_place" if sink is None else sink.mode
    return DeliveryFacts(
        mode,
        vault,
        {name: _entry(ctx, name, targets, sink) for name in names},  # type: ignore[arg-type]
    )


def _config(ctx: RunContext) -> dict:
    config = getattr(ctx, "config_dict", None)
    if isinstance(config, dict):
        return config
    return ctx.raw_cfg if ctx.raw_cfg is not None else {}


def _config_ref(ctx: RunContext, config: dict, *, restricted: bool) -> Any:
    from decoy_engine import ConfigRef, pipeline_config_hash
    from decoy_engine.reasons import approve_name

    from decoy.cli.evidence import hash_file

    def attempt(read: Callable[[], Any]) -> Any:
        try:
            return read()
        except Exception:
            return None

    # The config's file name is the positional operand. A restricted document carries none, so the
    # library record, the `--result` file and the `--json` member are one document that names no
    # operand; the hashes still identify the config.
    return ConfigRef(
        name=None if restricted else approve_name(ctx.config.name),
        file_sha256=attempt(lambda: hash_file(ctx.config)),
        semantic_hash=attempt(lambda: pipeline_config_hash(config)),
    )


def _native(ctx: RunContext) -> Any:
    from decoy_engine import NativeRoute

    route = ctx._native_route
    if route is None:
        return None
    return NativeRoute(applicable=route.applicable, state=route.state)


class _Executed(Protocol):
    @property
    def row_errors(self) -> tuple: ...


_E = TypeVar("_E", bound=_Executed)


@dataclass(frozen=True)
class _SinkCounts:
    """Count-only `execution_result` for `project_tables` on a sink run.

    A streamed table has no output, so `outputs[name].num_rows` answers from the sink's counts.
    `build_run_result` still gets the real execution."""

    outputs: dict[str, Any]
    row_errors: tuple

    @classmethod
    def of(cls, ctx: RunContext, execution: _E | None) -> _E | _SinkCounts | None:
        if ctx._sink_rows is None or execution is None:
            return execution
        counted = {name: SimpleNamespace(num_rows=n) for name, n in ctx._sink_rows.items()}
        return cls(counted, execution.row_errors)


def _build(
    ctx: RunContext,
    category: str | None,
    reason: Any,
    error_class: str | None,
    blocking_failed: bool,
    vault_failed: bool,
    early: bool,
    disclosure: Disclosure,
    blocked: PostScanBlock | None = None,
) -> tuple[VerifiedPayload, int]:
    from decoy_engine import Links, route_summary
    from decoy_engine.run_result import FailureInput, build_run_result, project_tables

    # A refusal before the run starts has read no config: it names none and holds no table.
    config = {} if early else _config(ctx)
    failed = category is not None
    facts = None if ctx._collector is None else ctx._collector.snapshot()
    execution = ctx._execution
    delivery = delivery_facts(ctx, config, vault_failed=vault_failed)
    tables = project_tables(
        config=config,
        execution_result=_SinkCounts.of(ctx, execution),
        facts=facts,
        delivery=delivery,
        run_failed=failed,
    )
    now = datetime.now(timezone.utc)
    elapsed = getattr(ctx, "elapsed", None)
    elapsed = time.perf_counter() - ctx.started if elapsed is None else elapsed
    document = build_run_result(
        tables=tables,
        execution_result=execution if blocked is None else _blocked_facts(blocked),
        failure=FailureInput(category, reason, error_class) if failed else None,  # type: ignore[arg-type]
        config_ref=None
        if early
        else _config_ref(ctx, config, restricted=disclosure is Disclosure.RESTRICTED),
        producer=_cli_version,
        invocation_id=ctx.invocation_id,
        exit_map=exit_codes.run_exit_map(),
        blocking_failed=blocking_failed,
        native=_native(ctx),
        chunked=ctx.chunked,
        route=None if execution is None else route_summary(execution.quality_metrics),
        sink=ctx._sink_fact,
        pre_checks=ctx._pre_checks,
        links=Links(log=None, evidence=None, baseline=None),
        started_at=_stamp(ctx._run_started_at),
        finished_at=_stamp(now),
        elapsed_s=max(0.0, float(elapsed)),
        phases=() if facts is None else facts.phases,
    )
    if blocked is not None:
        document = _with_verdict_blocking(document, blocked, len(ctx._pre_checks))
    restricted = disclosure is Disclosure.RESTRICTED
    payload = document.to_payload()
    payload["warnings"] = _capped(
        [*payload["warnings"], *_own_warnings(ctx, restricted=restricted)]
    )
    return verified_payload(document, _guarded(payload, restricted)), document.exit_code


def _own_warnings(ctx: RunContext, *, restricted: bool) -> list[dict]:
    """The warnings of the run that the engine did not raise, counted as the engine counts its
    own, which are in the document already. A restricted run names no table or column."""
    from decoy_engine.reasons import approve_name

    counts: dict[tuple, int] = {}
    raw, keyed = getattr(ctx, "raw_cfg", None), getattr(ctx, "resolver", None) is not None
    seeded = seed_warnings(raw, key_in_effect=keyed)
    for warning in (*seeded, *ctx._cli_warnings, *set_aside_warnings(ctx)):
        at = tuple(
            None if restricted else approve_name(warning.get(part)) for part in ("table", "column")
        )
        key = (warning["code"], *at)
        counts[key] = counts.get(key, 0) + warning.get("count", 1)
    return [
        {"code": code, "table": table, "column": column, "count": count}
        for (code, table, column), count in counts.items()
    ]


# The most warning entries a run result holds (the engine's model).
_MAX_WARNINGS = 256


def _capped(entries: list[dict]) -> list[dict]:
    """`entries` within the model's cap. Past it they fold by code, as the engine's own do last,
    so no count is lost."""
    if len(entries) <= _MAX_WARNINGS:
        return entries
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["code"]] = counts.get(entry["code"], 0) + entry["count"]
    return [{"code": c, "table": None, "column": None, "count": n} for c, n in counts.items()]


def _guarded(payload: dict, restricted: bool) -> dict:
    """The CLI's own value-free pass over the engine's payload, before it is minted.

    The engine already validates every leaf type. This pass covers the three fields that carry a
    name from the invocation: the config name (none on a restricted run), a table's output
    (a run-relative reference, dropped when absolute, and under `Disclosure.RESTRICTED` also when
    it spells an operand) and the `object_ref` and `storage_ref` of any reason record, which a
    restricted run drops when they spell an operand. A clean success keeps a valid delivery
    reference even when it spells the config's stem. A violation raises, so
    the build fails closed (`run_result_build_failed`) and no document is published."""
    from decoy import operands

    config = payload.get("config")
    if restricted and isinstance(config, dict) and config.get("name") is not None:
        raise ValueError("a restricted result names no config")
    for table in payload.get("tables") or ():
        delivery = table.get("delivery") or {}
        output = delivery.get("output")
        if output is not None and (
            Path(output).is_absolute() or (restricted and operands.matches(output))
        ):
            delivery["output"] = None  # delivered, with no file shown
    if restricted:
        _scrub_refs(payload)
    return payload


def _scrub_refs(node: object) -> None:
    """Null each `object_ref` and `storage_ref` that spells an operand, in every reason record."""
    from decoy import operands

    if isinstance(node, dict):
        for key in ("object_ref", "storage_ref"):
            value = node.get(key)
            if isinstance(value, str) and operands.matches(value):
                node[key] = None
        for child in node.values():
            _scrub_refs(child)
    elif isinstance(node, list):
        for child in node:
            _scrub_refs(child)


def _blocked_facts(blocked: PostScanBlock) -> object:
    """The facts the builder projects the post-scan check from, for a run the post-scan blocked:
    the engine raised before it returned an `ExecutionResult`, so the report rides on the error."""
    from decoy_engine import ExecutionResult
    from decoy_engine.reasons.route import POST_SCAN_INTEGRITY

    # The engine reads its check from this metrics key, and exports no other name for it.
    return ExecutionResult(outputs={}, quality_metrics={str(POST_SCAN_INTEGRITY): blocked.report})


def _with_verdict_blocking(document: _D, blocked: PostScanBlock, after: int) -> _D:
    """Mark the post-scan check, the one after the `after` pre-checks, with the verdict's own
    blocking flag.

    The engine fixes that flag to false (its post-scan reported only); a blocked run's check
    must say it blocked. Counts, codes and order stay as projected.
    """
    blocking = blocked.verdict.blocking
    scan = tuple(
        c.model_copy(
            update={
                "blocking": blocking,
                "status": c.status if c.status == "error" or not blocking else "failed",
            }
        )
        for c in document.checks[after:]
    )
    return document.model_copy(update={"checks": (*document.checks[:after], *scan)})


def build(
    ctx: RunContext,
    *,
    disclosure: Disclosure,
    category: str | None = None,
    reason: Any = None,
    error_class: str | None = None,
    blocking_failed: bool = False,
    vault_failed: bool = False,
    early: bool = False,
    blocked: PostScanBlock | None = None,
) -> Document:
    """The document of this run and its exit integer. `reason` is the engine's `ReasonRecord`.

    `blocked` is a `PostScanBlockedError` of a run that also ran a pre-scan: its report becomes
    the post-scan check after the pre-scan check. Without it the document is as before.

    `disclosure` is the run's one disclosure decision (`select_disclosure`); a restricted
    document names no config operand.

    `early` marks a refusal that came before the config was read: the document has no config,
    no table and no route.

    Never raises for a document defect: the exit then comes straight from `derive_outcome` with
    the same inputs, and the one stderr line names the exception class and the code only.
    """
    try:
        payload, code = _build(
            ctx,
            category,
            reason,
            error_class,
            blocking_failed,
            vault_failed,
            early,
            disclosure,
            blocked,
        )
    except Exception as exc:
        if ctx.state.mode is not OutputMode.quiet:
            ctx.state.err_console.print(
                warn("warning:"), f"run_result_build_failed ({type(exc).__name__})", markup=False
            )
        return Document(
            None,
            _FAILED,
            run_exit_code(category, blocking_failed=blocking_failed),
            restricted=disclosure is Disclosure.RESTRICTED,
        )
    return Document(payload, _BUILT, code, restricted=disclosure is Disclosure.RESTRICTED)


def plan_document(ctx: RunContext) -> Document:
    """The document of a `--explain-plan` run: a plan is not a run, so no run result is built
    or stored. Exit 0."""
    del ctx  # the same signature as `build`'s callers use; a plan has no per-run facts
    return Document(None, _NOT_BUILT, 0)


def members(document: Document) -> dict:
    """The `--json` members the document adds to a success envelope: `result` (when built) and
    `result_status`."""
    added: dict = {} if document.payload is None else {"result": document.payload.to_json()}
    added["result_status"] = document.status.to_json()
    return added


def error_members(document: Document) -> VerifiedResult:
    """The same members for a failure: the one document `write_file` already handed to the
    library and the `--result` file. The one producer of a `VerifiedResult`."""
    return verified_result(document.payload, document.status)


def library_member(outcome: StoreOutcome, *, restricted: bool) -> dict:
    """The `library` member of the envelope, from the run's final store outcome. A restricted run
    names no root: it is a path the user may have typed. The one projection of the outcome, applied
    after both store attempts, so the member never shows more than the document's disclosure."""
    library = outcome.to_json()
    return {k: v for k, v in library.items() if k != "root"} if restricted else library


def emit(ctx: RunContext, document: Document, payload: dict | None) -> None:
    """Write the run's one `--json` envelope: `payload` with the document's members added.

    A no-op outside `--json` and when `payload` is None. This and `finish` are the only places
    under `cli/run/` that write the envelope or end the process (G-RUN-ONE-EXIT).
    """
    document = write_file(ctx, document)
    if payload is not None:
        if "status" in payload:
            payload = {**payload, "status": exit_codes.outcome_word(document.exit_code)}
        if ctx.library_outcome is not None and "library" in payload:
            library = library_member(ctx.library_outcome, restricted=document.restricted)
            payload = {**payload, "library": library}
        emit_json(ctx.state, {**payload, **members(document)})


def finish(ctx: RunContext, document: Document, payload: dict | None = None) -> None:
    """Write the envelope, then end the run with the document's exit integer when it is not 0.

    Every exit of `decoy run` that has a document comes through here, so the integer in the
    document is the integer of the process. A stop that a library swallowed is the exception:
    the document says how the run ended, and the process exits by the signal.
    """
    emit(ctx, document, payload)
    if document.exit_code != 0:
        raise typer.Exit(code=document.exit_code)


@dataclass(frozen=True)
class HumanLine:
    """The stderr text and code of a run error when they differ from the JSON `error` and `code`.

    A capacity failure reads `error: capacity: <message>` on the terminal, while its JSON `error`
    has no label and its `code` stays a machine member.
    """

    text: SafeText | FallbackText
    code: str | None = None


def report_error(
    ctx: RunContext,
    document: Document,
    text: SafeText | FallbackText,
    *,
    code: str | None = None,
    hint: SafeText | FallbackText | None = None,
    context: ErrorContext | None = None,
    human: bool = True,
    human_line: HumanLine | None = None,
    stderr_line: bool = False,
    then: Callable[[], None] | None = None,
    document_code: str | None = None,
) -> None:
    """Write a run that ended outside the error arm, through the one error emitter.

    `--json`: the `decoy-error-v1` object with `context` and the document's members added.
    Other modes: the one stderr line (and `hint`), unless `human` is False (the
    interrupt prints its own). `human_line` replaces the stderr text and code when they differ
    from the JSON ones. `stderr_line` keeps the stderr line under `--json` too, for a run whose
    outputs are already written. `then` runs after the error is written (the `--verbose`
    traceback follows the error line). Does not end the run; `finish_error` does.
    """
    site = "run.report_error"
    text = checked_for_sink(text, site=site)
    if hint is not None:
        hint = checked_for_sink(hint, site=site)
    if human_line is not None:
        human_line = replace(human_line, text=checked_for_sink(human_line.text, site=site))
    document = write_file(ctx, document)
    shown_text = text if human_line is None else human_line.text
    shown_code = code if human_line is None else human_line.code
    if ctx.state.mode is OutputMode.json:
        if stderr_line:
            # The same emitter in its human form: one `error:` line on stderr, then the envelope.
            emit_error(
                replace(ctx.state, mode=OutputMode.default),
                "run",
                shown_text,
                code=shown_code,
                hint=hint,
            )
        emit_error(
            ctx.state,
            "run",
            text,
            code=code or document_code or _reason_code(document),
            hint=hint,
            context=with_notify_warnings(
                getattr(ctx, "notify_results", ()),
                with_set_aside_counts(ctx, with_cleanup(ctx, context)),
            ),
            result=error_members(document),
            status=exit_codes.outcome_word(document.exit_code),
        )
    elif human:
        emit_error(ctx.state, "run", shown_text, code=shown_code, hint=hint)
    if ctx.state.mode is not OutputMode.json and (line := set_aside_line(ctx)):
        ctx.state.err_console.print(line, markup=False, highlight=False, soft_wrap=True)
    if then is not None:
        then()


def _reason_code(document: Document) -> str | None:
    """The code of the run's reason record, for a `--json` error that named none."""
    payload = None if document.payload is None else document.payload.to_json()
    code = (((payload or {}).get("failure") or {}).get("reason") or {}).get("code")
    return code if is_reason_code(code) else None


def finish_error(
    ctx: RunContext, document: Document, text: SafeText | FallbackText, **kwargs: Any
) -> None:
    """`report_error`, then the exit of the document."""
    report_error(ctx, document, text, **kwargs)
    raise typer.Exit(code=document.exit_code)
