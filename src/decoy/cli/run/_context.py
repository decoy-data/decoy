"""The shared state of one `decoy run`, passed from phase to phase.

`run()` used to hold all of this as locals. The phases (`_prepare`, `_execute`, `_errors`,
`_render`, `_evidence`, `_flow`) now read and write the same names as fields of `RunContext`;
a field keeps the name of the local it replaced, leading underscore included. Slots make a
misspelled field raise `AttributeError` instead of quietly adding an attribute.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

import typer

from decoy import _native_gate, _resources, operands
from decoy._atomic import ATOMIC_WRITE_FAILED
from decoy._safe_messages import (
    SafeMessageError,
    fallback_text,
    label_of,
    message_of,
    token_text,
)
from decoy.cli.gate import GateFinding
from decoy.cli.io import (
    DuckDBFlag,
    DuckDBSourceError,
    LayoutError,
    Ledger,
    OutputPlacement,
    PipelineRef,
    ReportDestination,
    RunLayout,
    parse_flags,
    pipeline_label,
)
from decoy.ui.output import ErrorContext, OutputState, error_context
from decoy.ui.theme import warn
from decoy.ui.usage_text import TypedBadParameter

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# Rows per chunk when `--chunk-size` is not given. The option has no default of its own so a
# preview can tell whether it was passed.
DEFAULT_CHUNK_SIZE = 100_000

# The machine-readable `code` of each warning the CLI raises itself. Closed: a new code is
# added here, so the `--json` `warnings` vocabulary has one list. The engine-owned
# `delivery_rolled_back` is also accepted (`add_cli_warning`); it is read lazily so the engine
# stays out of CLI startup.
CLI_WARNING_CODES: frozenset[str] = frozenset(
    {
        "chunked_key_check_not_run",
        "delivery_cleanup_incomplete",
        "post_scan_report_write_failed",
        "run_result_build_failed",
        "run_result_write_failed",
    }
)


# The one owner of the delivery-cleanup warning: its code, its text, and the typed record the
# failure envelope shows. `_deliver` records it, `with_cleanup` projects it, nothing else spells it.
CLEANUP_CODE = "delivery_cleanup_incomplete"
CLEANUP_TEXT = (
    "delivery finished, but cleaning up after it did not: a temporary file may remain beside "
    "the outputs."
)

# The machine-readable `code` of each refusal the CLI raises itself for a delivery. Closed, like
# `CLI_WARNING_CODES`: a new code is added here and pinned by a registry test.
DELIVERY_SIDE_FILE_BUSY = "delivery_side_file_busy"
CLI_REFUSAL_CODES: frozenset[str] = frozenset({DELIVERY_SIDE_FILE_BUSY, ATOMIC_WRITE_FAILED})


class RunRefusal(SafeMessageError):
    """A refusal `decoy run` raises itself, before or after the engine runs.

    `_errors.refused` turns it into the run result document, the one stderr line and the exit.
    The text is typed (`SafeText`) and names flags and codes, never a value. Raise one only
    after any `except` block has closed, so it carries no `__context__` (the document never
    holds the cause).
    """

    category = "usage"  # the run result's failure category; the exit integer comes from the map

    def __init__(self, text: object, *, code: str | None = None) -> None:
        super().__init__(text)
        self.code = code

    @property
    def text(self) -> "SafeText":
        """The typed text, or the class label when a plain `str` was refused at construction."""
        return message_of(self) or label_of(self)


_PARAMETER_FALLBACK = fallback_text("invalid command-line parameter.")


def parameter_fallback_text() -> "SafeText":
    """The one sentence shown for a parameter refusal that carries no text of its own."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("invalid command-line parameter."))


class ParameterRefusal(TypedBadParameter):
    """A `--master-key` or `--key-label` refusal. Exit 2 when the failed parameter was on argv,
    exit 1 when it came from `DECOY_MASTER_KEY`. The run result document carries the typed text,
    which names a flag and a rule, never a value."""

    def __init__(self, text: object, *, param: str) -> None:
        # `param` names the parameter that failed (`master_key` or `key_label`); `_flow` reads
        # where that parameter came from to pick the exit (`exit_codes.parameter_exit`).
        super().__init__(text, fallback=_PARAMETER_FALLBACK)
        self.failed_param = param


class UsageRefusal(RunRefusal):
    """A request the CLI refuses before the run starts (exit 1): a bad `--notify`, a `--rows`
    preview that cannot run, `--fidelity` with no mask table."""


class EvidenceWriteRefusal(RunRefusal):
    """The `--evidence-out` manifest could not be written after the outputs (exit 3)."""

    category = "runtime"


class IntegrityWriteRefusal(RunRefusal):
    """The post-scan report could not be written after the outputs (exit 3)."""

    category = "runtime"


class DeliveryRefusal(RunRefusal):
    """The delivery stage delivered nothing and no decision withheld the run (exit 3).

    `code` is the engine's reason code for the cause; the text is fixed.
    """

    category = "runtime"


class Disclosure(str, Enum):
    """How much of the invocation a terminal output may repeat.

    `RESTRICTED` holds for a run that ended in an error and for a run whose verdict is findings
    (exit 4): neither prints, writes or sends text derived from an operand (the config file name
    above all). `ORDINARY` is the success output. `select_disclosure` is the one place that
    decides; the document builder, the notification event, the human renderer and the JSON
    renderer all take the result and none re-derives it.
    """

    ORDINARY = "ordinary"
    RESTRICTED = "restricted"


def select_disclosure(*, failed: bool, blocking_failed: bool) -> Disclosure:
    """The disclosure of this run's terminal output.

    `failed` is true on error entry (an exception or a typed refusal). `blocking_failed` is the
    existing blocking decision (`_deliver.blocking_failed`: enforced failed checks or a withheld
    delivery), which a completed run reaches without an exception.
    """
    return Disclosure.RESTRICTED if failed or blocking_failed else Disclosure.ORDINARY


class Mode(str, Enum):
    mask = "mask"
    generate = "generate"


class NotifyOn(str, Enum):
    success = "success"
    failure = "failure"
    always = "always"


class PlanView(Protocol):
    """The part of the engine's `RoutePlan` that `--explain-plan` reads."""

    @property
    def route(self) -> str: ...
    @property
    def route_reason(self) -> str: ...
    @property
    def lane(self) -> str | None: ...
    @property
    def chunk_class(self) -> str | None: ...
    @property
    def chunk_class_reason(self) -> str | None: ...
    @property
    def rejections(self) -> Mapping[str, str]: ...
    @property
    def probe_required(self) -> bool: ...


@dataclass(frozen=True)
class LabelResolution:
    """The label a library record is stored with, or the failed outcome that stops the store.

    `label` is None for a restricted record: it carries no label by design, so that is a
    successful resolution and `failed` stays None."""

    label: str | None = None
    failed: Any = None


def library_label(config: Path, *, restricted: bool) -> LabelResolution:
    """The record label of this run (`decoy.cli.io.pipeline_label`, the resolver `library list`
    uses) for an ordinary run; none for a restricted one, whose record is never labeled (a
    restricted record does not depend on a path it will not store). A layout fault gives a failed
    `StoreOutcome` carrying its code: a record is lost, the run is not."""
    if restricted:
        return LabelResolution()
    from decoy_engine.reasons import warning

    from decoy.cli.library import StoreOutcome

    try:
        return LabelResolution(pipeline_label(config))
    except LayoutError as exc:
        return LabelResolution(
            failed=StoreOutcome(
                "failed", code=str(getattr(exc, "code", None) or warning.LIBRARY_WRITE_FAILED)
            )
        )


def _duckdb_flag(value: str) -> DuckDBFlag | DuckDBSourceError:
    try:
        (flag,) = parse_flags([value])
    except DuckDBSourceError as refusal:
        return refusal
    return flag


@dataclass(slots=True)
class RunContext:
    """Options, then the state each phase sets for the next; see the module docstring."""

    # The 27 options of `decoy run`, as `run()` receives them.
    pipeline: PipelineRef | None
    all_: bool
    cli: typer.Context
    mode: Mode
    json_: bool
    quiet: bool
    verbose: bool
    master_key: str
    mask_secret: str
    chunked: bool
    chunk_size: int | None
    max_memory: str | None
    threads: str | None
    vault: Path
    key_label: str
    evidence_out: Path
    no_library: bool
    result: Path | None
    integrity_out: Path | None
    out_dir: Path | None
    notify: list[str]
    notify_on: NotifyOn
    native: bool
    no_native: bool
    explain_plan: bool
    fidelity: bool
    check_output: bool
    check_output_enforce: bool
    duckdb_source: list[str]
    no_subset: bool
    otel_endpoint: str
    rows: int | None
    sample: int | None
    sample_root: str | None
    state: OutputState

    # Set by `_flow.execute` from `pipeline`, or from the project's only pipeline.
    config: Path = field(init=False)
    given_as: str = field(init=False, default="path")  # "name" for a project name
    # The project's only member, picked because the command named none: the run folder's origin tag.
    only_member: bool = field(init=False, default=False)

    # Set before the try block.
    config_str: str = field(init=False)
    notify_channels: list = field(init=False)
    raw: object = field(init=False)
    saved_findings: list[GateFinding] = field(init=False)
    config_read_error: Exception | None = field(init=False)
    raw_cfg: dict | None = field(init=False)
    yaml_mode: str = field(init=False)
    resolver: Any = field(init=False)
    # S5 report flags. `post_validation` is on when EITHER post-validate flag
    # is set (--check-output-enforce implies --check-output); it feeds the
    # engine kwarg. `_report_flags` gates the --chunked rejection below. The
    # non-chunked branch stamps `_report_quality_metrics` so the tail can
    # render the requested sections and apply the enforce -> EXIT_FINDINGS map.
    post_validation: bool = field(init=False)
    _report_flags: bool = field(init=False)
    _run_started_at: datetime = field(init=False)
    started: float = field(init=False)
    # True from the moment `_execute.execute` hands the pipeline to the engine. A failure before
    # it is a refusal (nothing ran); one after it is a run that failed, whatever its category.
    execution_started: bool = field(init=False, default=False)
    # One id per command: the run folder name, the evidence `run_id` and later records share it.
    invocation_id: str = field(init=False)
    # Where this run writes; opened by `_execute` once the gate has passed.
    layout: RunLayout | None = field(init=False, default=None)
    # The one engine progress sink (`_progress.ProgressFanout`), built by `_flow`.
    progress: Any = field(init=False, default=None)
    # SHA-256 of the YAML bytes read; the post-scan report and its file (`cli/io`, SCAN-ML C2a).
    config_sha256: str | None = field(init=False, default=None)
    _post_scan: dict | None = field(init=False, default=None)
    _post_scan_file: ReportDestination | None = field(init=False, default=None)
    # The report destination once its write returned on a route with no strict stage. Set by
    # nothing else, and independent of any target receipt: a run that delivered no target can
    # still have written its report, and a later failure must still name it.
    _report_published: ReportDestination | None = field(init=False, default=None)
    # The run-start pre-scan verdict and the checks the result builder puts first (`_pre_scan`).
    _pre_scan: Any = field(init=False, default=None)
    _pre_checks: tuple = field(init=False, default=())
    # The run-result collector riding on that sink, and the engine's `ExecutionResult` of the plain
    # branch; the one result builder (`_result`) reads both.
    _collector: Any = field(init=False, default=None)
    _execution: Any = field(init=False, default=None)

    # `--sample`: the project found for the pipeline, the library holding its scratch, the
    # private scratch folder every sample output lands in (`_scratch`, cleared when discarded) and
    # the same folder kept as `_sample_dir` so a later check still sees where it was (`_sample`).
    _sample_project: Any = field(init=False, default=None)
    _sample_library: Any = field(init=False, default=None)
    _scratch: Path | None = field(init=False, default=None)
    _sample_dir: Path | None = field(init=False, default=None)
    _sample_request: Any = field(init=False, default=None)

    # Temp dir holding Parquet snapshots acquired from --duckdb-source inputs;
    # created only when the flag is used, torn down in the run's finally.
    _duckdb_tmpdir: Path | None = field(init=False, default=None)

    # Sentinels for evidence manifest building (set on successful plain run).
    _ev_config_dict: dict | None = field(init=False, default=None)
    _ev_engine_version: str | None = field(init=False, default=None)
    _ev_row_counts: dict | None = field(init=False, default=None)
    _ev_timings: tuple = field(init=False, default=())
    _ev_engine_warnings: tuple = field(init=False, default=())
    # The library's `StoreOutcome` for this run's evidence record; None until stored or skipped.
    library_outcome: Any = field(init=False, default=None)
    _duckdb: tuple[Any, ...] = field(init=False, default=())  # parsed once: flag or refusal
    # The library root this run resolved, once (`library_choice`); None until first asked.
    _library: Any = field(init=False, default=None)
    # Row count for the --notify event; unconditional (unlike _ev_row_counts,
    # which only fills for --evidence-out). None for --chunked runs (no
    # ExecutionResult to count).
    _notify_row_count: int | None = field(init=False, default=None)
    # The publication ledger: table to the file a writer has finished publishing. `--json`
    # `outputs` and `output_dir` come only from it.
    _published: Ledger = field(init=False, default_factory=Ledger)
    # The delivery sink of this run (`cli.io._delivery.DeliverySink`), opened by `_execute`.
    _sink: Any = field(init=False, default=None)
    # Why the run did or did not pass the engine the target sink: "used" or a reason code; None
    # when no decision was made (a refusal before `execute`). `_sink_rows` is the sink's count
    # per table on a sink run.
    _sink_fact: str | None = field(init=False, default=None)
    _sink_rows: dict[str, int] | None = field(init=False, default=None)
    # Attempt files `(attempt, final)` the sink publishes after the visibility point, and the
    # evidence manifest they were written from.
    _attempts: list[tuple[Path, Path]] = field(init=False, default_factory=list)
    # Finals of attempts not yet published. A path leaves only when its publish returned, so a
    # failure of any kind leaves it here and the run never shows it as this run's report.
    _unpublished: set[Path] = field(init=False, default_factory=set)
    # An attempt file left behind after its publish; reported once as an incomplete cleanup.
    _cleanup_incomplete: bool = field(init=False, default=False)
    _manifest: dict | None = field(init=False, default=None)
    # Per-table {name, rows, path} for the summary; rows is None on a chunked run.
    _table_records: list[dict] = field(init=False, default_factory=list)
    # Native route classification (Phase 3.1), set on a successful run for
    # the run-summary line and JSON record.
    _native_route: _native_gate.RouteClassification | None = field(init=False, default=None)
    _resources_record: dict | None = field(init=False, default=None)
    # Warnings the CLI raises itself (`code`, `message`); they join the engine's in the summary.
    _cli_warnings: list[dict] = field(init=False, default_factory=list)
    # The engine's sink, kept so the run's end can release it when the engine never aborted it.
    _target_sink: Any = field(init=False, default=None)
    _report_quality_metrics: dict | None = field(init=False, default=None)
    # The engine's `quality_metrics["subset"]` block: counts and fingerprint when the config's
    # `subset:` was applied, `{"applied": False}` under `--no-subset`, None when it has none.
    _subset_metrics: dict | None = field(init=False, default=None)
    # `--rows` preview: the sampled tables, set by `_execute.execute_preview`.
    _preview_tables: list[dict] = field(init=False, default_factory=list)

    # Set by `_prepare.prepare`, read by `_execute.execute`. `engine_version` is bound where the
    # lazy engine import runs, not at construction.
    config_dict: dict = field(init=False)
    gate_result: _native_gate.PreGateResult = field(init=False)
    any_generate: bool = field(init=False)
    native_intent: _native_gate.NativeIntent = field(init=False)
    _res: _resources.Resolved = field(init=False)
    sources: dict = field(init=False)
    key_provider: Any = field(init=False)
    vault_writer: Any = field(init=False)
    engine_version: str = field(init=False)

    # Set by the success tail.
    elapsed: float = field(init=False)
    notify_results: list[dict] = field(init=False)

    def __post_init__(self) -> None:
        self._duckdb = tuple(_duckdb_flag(value) for value in self.duckdb_source)

    def duckdb_flags(self) -> list[DuckDBFlag]:
        """Every `--duckdb-source` flag; the first that did not parse or resolve refuses here."""
        for flag in self._duckdb:
            if isinstance(flag, DuckDBSourceError):
                raise flag
        return list(self._duckdb)

    def add_cli_warning(self, code: str, message: str, **at: str) -> None:
        """Record a CLI warning for the run summary, the only place it is printed. `at` is the
        `table` and `column` it is about, if any."""
        from decoy_engine.reasons.decoy import DELIVERY_POINTER_MOVED, DELIVERY_ROLLED_BACK
        from decoy_engine.reasons.plan import NAMESPACE_KEY_TYPES_DIFFER
        from decoy_engine.reasons.warning import DRIFT_NOT_CHECKED

        engine_codes = (
            DELIVERY_POINTER_MOVED,
            DELIVERY_ROLLED_BACK,
            DRIFT_NOT_CHECKED,
            NAMESPACE_KEY_TYPES_DIFFER,
        )
        if code not in CLI_WARNING_CODES and code not in engine_codes:
            raise ValueError(f"unknown CLI warning code: {code!r}")
        self._cli_warnings.append({"code": code, "message": message, **at})


def sample_discarded(ctx: RunContext) -> bool:
    """Whether a sample's scratch folder was taken and then removed: nothing it held may be named."""
    return ctx.sample is not None and ctx._sample_dir is not None and ctx._scratch is None


def subset_request(ctx: RunContext) -> object:
    """The `subset_request` the engine call takes: the run's own, or the sample's.

    A sample with no request raises, so it can never reach the engine with the run's request and
    mask the whole source into scratch.
    """
    if ctx.sample is None:
        return "skip" if ctx.no_subset else "config"
    if ctx._sample_request is None:
        raise RuntimeError("a sample reached the engine without its request")
    return ctx._sample_request


def delivery_withheld(ctx: RunContext) -> bool:
    """Whether the sink withheld this delivery for the post-scan rule. The strict stage withholds;
    a sample withholds on any route, because its blocked rows must not stay in scratch."""
    sink = ctx._sink
    return sink is not None and sink.withheld and (sink.mode == "strict" or ctx.sample is not None)


def output_withheld(ctx: RunContext) -> bool:
    """What every renderer says of the output of a run the sink held back: withheld when nothing
    of it is on disk, else written. A sample's scratch folder is removed whole."""
    sink = ctx._sink
    if sink is None or not sink.withheld:
        return False
    return ctx.sample is not None or not ctx._published


def outputs_shown(ctx: RunContext) -> bool:
    """Whether a renderer may name where the run's outputs are: the one receipt check. On the
    strict route an uncertain or missing receipt shows no location, though the run delivered."""
    if sample_discarded(ctx):
        return False
    sink = ctx._sink
    return sink is None or sink.mode != "strict" or sink.confirmed


def shown_published(ctx: RunContext) -> Ledger:
    """The ledger as a renderer may show it."""
    return ctx._published if outputs_shown(ctx) else Ledger()


def output_placement(ctx: RunContext) -> OutputPlacement:
    """Where this run's relative outputs land, for the gate: the typed `--out-dir`, else the
    project run folder; the typed side files join the collision rule either way."""
    typed = tuple(
        (flag, path)
        for flag, path in (
            ("--evidence-out", ctx.evidence_out),
            ("--integrity-out", ctx.integrity_out),
            ("--vault", ctx.vault),
            ("--result", ctx.result),
        )
        if path is not None
    )
    # A good entry stays protected beside a bad one, whose refusal still writes a result document.
    databases = [flag.database for flag in ctx._duckdb if isinstance(flag, DuckDBFlag)]
    library = library_choice(ctx).root
    if ctx._sample_dir is not None:
        # Judged on the scratch folder, kept after a discard so a late `--result` check agrees.
        sample = OutputPlacement.fixed(
            ctx._sample_dir,
            typed,
            ctx.chunked,
            tuple(databases),
            library,
            result_allowlist=True,
        )
        return replace(sample, secret_ref=ctx.mask_secret)
    if ctx.out_dir is not None:
        fixed = OutputPlacement.fixed(ctx.out_dir, typed, ctx.chunked, tuple(databases), library)
        return replace(fixed, secret_ref=ctx.mask_secret)
    return OutputPlacement(
        secret_ref=ctx.mask_secret,
        typed=typed,
        chunked=ctx.chunked,
        inputs=tuple(databases),
        library=library,
        result_allowlist=ctx.sample is not None,
    )


@dataclass(frozen=True)
class LibraryChoice:
    """Where this run's records go: `root` is the resolved library root, or None when records
    are off or the project finder refused (the gate reports that). `code` is set when the root
    could not be resolved: the run delivers, stores nothing and warns once."""

    root: Path | None = None
    code: str | None = None


def library_choice(ctx: RunContext) -> LibraryChoice:
    """The library root of this run, resolved once and kept on the context.

    The gate, the evidence store and the result store all read this one answer, so a root the
    gate did not check is never written. A root that cannot be resolved (`library_path_unsafe`)
    is warned about here, once, and recorded as the run's failed library outcome; the run's exit
    code is its own (plan 4.17).
    """
    if ctx._library is None:
        ctx._library = _resolve_library(ctx)
    return ctx._library


def _resolve_library(ctx: RunContext) -> LibraryChoice:
    # A sample with a scratch folder stores no evidence and no run-result record (L3b, 1.x); a
    # refusal before the folder keeps the run's own library, so `--result` still avoids it.
    if ctx.no_library or ctx.rows is not None or ctx._sample_dir is not None:
        return LibraryChoice()
    from decoy.cli.library import LibraryError, StoreOutcome, resolve_root

    try:
        found = resolve_root(pipeline=Path(ctx.config))
    except LayoutError:
        return LibraryChoice()
    except LibraryError as exc:
        ctx.library_outcome = StoreOutcome("failed", code=exc.code)
        # Not gated on --quiet: a warning about a lost record is not chatter.
        ctx.state.err_console.print(
            warn("warning:"),
            f"{exc.code}: the run's records were not stored in the library",
            markup=False,
        )
        return LibraryChoice(code=exc.code)
    return LibraryChoice(root=found.path) if found.records else LibraryChoice()


def cleanup_typed() -> "SafeText":
    """The cleanup text as typed text, which the error sink takes (a plain `fallback_text` is a
    string and is refused there). The engine loads here, never at import."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "delivery finished, but cleaning up after it did not: a temporary file may remain "
            "beside the outputs."
        ),
    )


def cleanup_noted(ctx: RunContext) -> bool:
    """Whether a delivery cleanup left something behind (the warning is on the context)."""
    return any(w["code"] == CLEANUP_CODE for w in ctx._cli_warnings)


def with_cleanup(ctx: RunContext, context: ErrorContext | None) -> ErrorContext:
    """`context` with the cleanup `warnings` member added when a cleanup was left."""
    merged = error_context()
    if context is not None:
        merged.update(context)
    if cleanup_noted(ctx):
        merged["warnings"] = [
            error_context(
                code=token_text(operands.owned(CLEANUP_CODE)),
                table=None,
                column=None,
                message=cleanup_typed(),
                detail=None,
            )
        ]
    return merged
