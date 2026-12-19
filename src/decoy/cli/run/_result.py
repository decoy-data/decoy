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

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

import typer

from decoy._atomic import AtomicWriteError, WriteMode, describe, write_local_target
from decoy._safe_messages import FallbackText, checked_for_sink
from decoy._version import __version__ as _cli_version
from decoy.cli import exit_codes
from decoy.cli.exit_codes import run_exit_code
from decoy.cli.io import RESULT_PREFIX, declared_format, result_not_replaceable
from decoy.cli.run._context import (
    RunContext,
    delivery_withheld,
    library_choice,
    library_label,
    output_placement,
    shown_published,
)
from decoy.cli.run._error_members import typed_members
from decoy.ui.output import (
    ErrorContext,
    OutputMode,
    VerifiedResult,
    emit_error,
    emit_json,
    error_context,
    verified_result,
)
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.cli.io import DeliverySink


CLEANUP_CODE = "delivery_cleanup_incomplete"


def cleanup_noted(ctx: RunContext) -> bool:
    """Whether a delivery cleanup left something behind (the warning is on the context)."""
    return any(w["code"] == CLEANUP_CODE for w in ctx._cli_warnings)


def _with_cleanup(ctx: RunContext, context: ErrorContext | None) -> ErrorContext:
    """`context` with the cleanup `warnings` member added when a cleanup was left."""
    merged = error_context()
    if context is not None:
        merged.update(context)
    merged.update(typed_members(cleanup_member(ctx)))
    return merged


def cleanup_member(ctx: RunContext) -> dict:
    """The `warnings` member of an error envelope when a cleanup was left, else nothing."""
    if not cleanup_noted(ctx):
        return {}
    from decoy.ui.summary import warning_records

    return {
        "warnings": warning_records([], [w for w in ctx._cli_warnings if w["code"] == CLEANUP_CODE])
    }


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

_BUILT = {"document": "built", "file": "not_requested", "code": None}
_FAILED = {"document": "failed", "file": "not_requested", "code": "run_result_build_failed"}


@dataclass(frozen=True)
class Document:
    """What the builder hands back: the `result` payload (None when the build failed), the
    `result_status` member and the run's exit integer."""

    payload: dict | None
    status: dict
    exit_code: int


def collect(ctx: RunContext) -> Callable[[Any], None]:
    """Start the run's collector and return the consumer to put on the progress sink."""
    from decoy_engine.run_result import RunResultCollector

    ctx._collector = RunResultCollector()
    return ctx._collector.on_event


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _output(ctx: RunContext, path: Path) -> str | None:
    """The file as the run folder (or `--out-dir`) names it, else its file name."""
    resolved = Path(path).resolve()
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    if folder is not None and folder in resolved.parents:
        return resolved.relative_to(folder).as_posix()
    return resolved.name


def _entry(ctx: RunContext, name: str, targets: dict, sink: DeliverySink | None = None) -> Any:
    from decoy_engine import TableDelivery

    if sink is not None and delivery_withheld(ctx):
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
            output=_output(ctx, published) if name in shown_published(ctx) else None,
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


def _config_ref(ctx: RunContext, config: dict) -> Any:
    from decoy_engine import ConfigRef, pipeline_config_hash
    from decoy_engine.reasons import approve_name

    from decoy.cli.evidence import hash_file

    def attempt(read: Callable[[], Any]) -> Any:
        try:
            return read()
        except Exception:
            return None

    return ConfigRef(
        name=approve_name(ctx.config.name),
        file_sha256=attempt(lambda: hash_file(ctx.config)),
        semantic_hash=attempt(lambda: pipeline_config_hash(config)),
    )


def _native(ctx: RunContext) -> Any:
    from decoy_engine import NativeRoute

    route = ctx._native_route
    if route is None:
        return None
    state = route.state if route.state in ("pandas", "native", "unified_slice") else None
    return NativeRoute(applicable=route.applicable, state=state)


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
    blocked: PostScanBlock | None = None,
) -> tuple[dict, int]:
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
        config_ref=None if early else _config_ref(ctx, config),
        producer=_cli_version,
        invocation_id=ctx.invocation_id,
        exit_map=exit_codes.RUN_EXIT_MAP,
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
    return document.to_payload(), document.exit_code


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

    `early` marks a refusal that came before the config was read: the document has no config,
    no table and no route.

    Never raises for a document defect: the exit then comes straight from `derive_outcome` with
    the same inputs, and the one stderr line names the exception class and the code only.
    """
    try:
        payload, code = _build(
            ctx, category, reason, error_class, blocking_failed, vault_failed, early, blocked
        )
    except Exception as exc:
        if ctx.state.mode is not OutputMode.quiet:
            ctx.state.err_console.print(
                warn("warning:"), f"run_result_build_failed ({type(exc).__name__})", markup=False
            )
        return Document(
            None, dict(_FAILED), run_exit_code(category, blocking_failed=blocking_failed)
        )
    return Document(payload, dict(_BUILT), code)


def _placement_refused(ctx: RunContext) -> str | None:
    """A reason code when the gate's layout rules refuse this run's outputs with `--result` among them.

    The same check the gate runs before a source is read, run again here because a refusal that
    came before the gate (a bad `--notify`, a bad key) never reached it, and because the gate's
    own refusal for a colliding `--result` must not then write the file it refused. Any layout
    fault blocks the write: the result path is then not known to be clear of the outputs. Fails
    closed on an error, and then the code names the exception class.
    """
    from decoy.cli.gate import layout_findings, parse_pipeline_yaml

    try:
        raw = getattr(ctx, "raw", None)
        if raw is None:
            pipeline = parse_pipeline_yaml(ctx.config)[0]
            raw = pipeline.config if pipeline is not None else None
        config = raw if isinstance(raw, dict) else {}
        found = layout_findings(ctx.config, config, output_placement(ctx))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return f"output_path_refused_{type(exc).__name__}"
    return "output_path_refused" if found else None


def _store_record(ctx: RunContext, document: Document) -> None:
    """Store the document as a `run-result` record: the one store call, so every exit path that
    writes the envelope stores it, built once by `build`. Never changes the exit code (plan 4.17).

    A preview, `--no-library`, a refusal before the run starts, a failed build and a second call
    for the same run store nothing, and neither does a run whose evidence store already failed
    (it warned once; the root is the cause). "Before the run starts" is `ctx.execution_started`,
    never the failure category: a post-start engine fault can be a `usage` failure.
    """
    if (
        ctx.no_library
        or ctx.rows is not None
        or document.payload is None
        or not ctx.execution_started
    ):
        return
    choice = library_choice(ctx)
    prior = ctx.library_outcome
    if prior is not None and (prior.result or prior.status == "failed"):
        return
    from decoy.cli.library import store_run_result

    label = library_label(ctx.config)
    outcome = (
        store_run_result(
            document.payload,
            root=choice.root,
            label=label,
            invocation_id=ctx.invocation_id,
            prior=prior,
        )
        if isinstance(label, str)
        else label
    )
    ctx.library_outcome = outcome
    # Not gated on --quiet: a warning about a lost record is not chatter.
    if outcome.status == "failed":
        ctx.state.err_console.print(
            warn("warning:"),
            f"{outcome.code}: the run's result record was not stored in the library",
            markup=False,
        )


def _file_bytes(payload: dict) -> bytes:
    """The `--result` file bytes: `schema` first, so a later sample can tell by the prefix alone
    that the file is a result. Raises OSError if the prefix is not the one the check expects."""
    ordered = {"schema": payload.get("schema")} | {
        k: v for k, v in payload.items() if k != "schema"
    }
    body = json.dumps(ordered, indent=2).encode("utf-8")
    if not body.startswith(RESULT_PREFIX):
        raise OSError("result prefix")
    return body


def _write_file(ctx: RunContext, document: Document) -> Document:
    """Write the document to `--result` and return it with `result_status.file` filled.

    The one writer of the file: `emit` and `report_error` call it before the envelope is
    written, so the envelope can say whether the file landed. The path goes through the
    placement rules first, then `write_local_target` (replace, atomic). A failure is one stderr
    line with the code and no path, and never changes the exit integer.
    """
    _store_record(ctx, document)
    if ctx.result is None:
        return document
    status = dict(document.status)
    code = None
    if document.payload is None:
        code = status["code"]
    elif ctx.sample is not None and result_not_replaceable(ctx.result):
        # The one allowlist for a sample's result, on every exit path: nothing else is replaced.
        code = "output_path_refused"
    elif (refused := _placement_refused(ctx)) is not None:
        code = refused
    else:
        try:
            body = _file_bytes(document.payload)
            write_local_target(ctx.result, body, WriteMode.REPLACE)
        except (AtomicWriteError, OSError) as exc:
            code = describe(exc) if isinstance(exc, AtomicWriteError) else type(exc).__name__
    if code is None:
        status["file"] = "written"
        if ctx.state.mode is OutputMode.default:
            ctx.state.console.print("Result:", str(ctx.result), markup=False)
    else:
        status["file"] = "failed"
        if document.payload is not None:
            status["code"] = "run_result_write_failed"
            if ctx.state.mode is not OutputMode.quiet:
                ctx.state.err_console.print(
                    warn("warning:"), f"run_result_write_failed ({code})", markup=False
                )
    return replace(document, status=status)


def members(document: Document) -> dict:
    """The `--json` members the document adds to a success envelope: `result` (when built) and
    `result_status`."""
    added: dict = {} if document.payload is None else {"result": document.payload}
    added["result_status"] = document.status
    return added


def error_members(document: Document) -> VerifiedResult:
    """The same members for a failure, audited against the operands of this invocation before
    anything is written. The one producer of a `VerifiedResult`."""
    return verified_result(document.payload, document.status)


def emit(ctx: RunContext, document: Document, payload: dict | None) -> None:
    """Write the run's one `--json` envelope: `payload` with the document's members added.

    A no-op outside `--json` and when `payload` is None. This and `finish` are the only places
    under `cli/run/` that write the envelope or end the process (G-RUN-ONE-EXIT).
    """
    document = _write_file(ctx, document)
    if payload is not None:
        if ctx.library_outcome is not None and "library" in payload:
            payload = {**payload, "library": ctx.library_outcome.to_json()}
        emit_json(ctx.state, {**payload, **members(document)})


def finish(ctx: RunContext, document: Document, payload: dict | None = None) -> None:
    """Write the envelope, then end the run with the document's exit integer when it is not 0.

    Every exit of `decoy run` that has a document comes through here, so the integer in the
    document is the integer of the process.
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
    document = _write_file(ctx, document)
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
            code=code,
            hint=hint,
            context=_with_cleanup(ctx, context),
            result=error_members(document),
        )
    elif human:
        emit_error(ctx.state, "run", shown_text, code=shown_code, hint=hint)
    if then is not None:
        then()


def finish_error(
    ctx: RunContext, document: Document, text: SafeText | FallbackText, **kwargs: Any
) -> None:
    """`report_error`, then the exit of the document."""
    report_error(ctx, document, text, **kwargs)
    raise typer.Exit(code=document.exit_code)
