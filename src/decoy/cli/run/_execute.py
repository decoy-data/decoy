"""How `decoy run` executes: the one `run_pipeline` call (plain, or `--chunked` as strict stream),
and the source and target I/O."""

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

from decoy import _native_gate, _resources
from decoy._safe_messages import FixedMessageError, fallback_text, name_text
from decoy.cli import gen
from decoy.cli.extras import (
    check_cloud_endpoints,
    check_cloud_endpoints_supported,
    check_geo_extra,
)
from decoy.cli.gate import shown_notice_names
from decoy.cli.io import (
    DuckDBSourceError,
    TargetSink,
    check_target_formats,
    declared_file_path,
    declared_sources,
    duckdb_probe_config,
    lazy_sources,
    open_run_layout,
    prepared_sources,
    quarantine_enabled,
    read_source,
    refuse_missing_targets,
    refuse_unchecked_chunked,
    report_file,
    resolved_source_config,
    run_report,
)
from decoy.cli.run import _progress
from decoy.cli.run._context import (
    DEFAULT_CHUNK_SIZE,
    PlanView,
    RunContext,
    UsageRefusal,
    subset_request,
)
from decoy.cli.run._deliver import deliver as _deliver
from decoy.cli.run._deliver import open_sink
from decoy.cli.run._emptied import emptied_cells
from decoy.cli.run._outputs import rows_set_aside
from decoy.cli.run._sink_policy import open_target_sink, record_rows, sink_unused_reason
from decoy.cli.run._vault import _commit_vault
from decoy.ui import stop_signals
from decoy.ui.output import OutputMode
from decoy.ui.progress import memory_event_text, memory_fit_notice
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy.cli.io import PreparedDeclaredSources


class _ChunkedGenerateError(FixedMessageError):
    """--chunked with a generate-table config; user error (exits EXIT_INPUT)."""


class _ChunkedQuarantineError(FixedMessageError):
    """--chunked with quarantine enabled; user error (exits EXIT_INPUT).

    A streamed run keeps no output resident, so the rows quarantine would hold are never
    written there. Refused before any source is read rather than run without the quarantine
    the config asks for.
    """


class _ChunkedIntegrityError(FixedMessageError):
    """--chunked with post-scan integrity requested; user error (exits EXIT_INPUT).

    The chunked path never runs the relationship key check, so a config that asks for it is
    refused before any source is read rather than run unchecked.
    """


_CHUNKED_INTEGRITY_MESSAGE = fallback_text(
    "--chunked does not support post-scan integrity (post_scan.integrity is true). "
    "Run without --chunked, or turn post_scan.integrity off."
)


def _refuse_chunked_stream_unavailable(validated: dict) -> None:
    """Raise the engine's `runtime.streaming_unavailable` for a config strict stream cannot take.

    `stream_precheck` is the engine's own config-only predicate (some declared types keep the
    output resident), so the refusal here and the one `run_pipeline` would raise cannot differ.
    It reads no data, so it runs before DuckDB staging, pre-scan or any profile.
    """
    from decoy_engine import ExecutionError, reasons
    from decoy_engine.execution import stream_precheck

    if stream_precheck(validated) is not None:
        raise ExecutionError(
            code=reasons.runtime.STREAMING_UNAVAILABLE,
            message="--chunked needs a streaming route and none applies to this config",
        )


def _refuse_chunked_integrity_requested(validated: dict) -> None:
    """Raise when a validated config cannot take `--chunked`: a stream the engine refuses
    from the config alone, or post-scan integrity requested."""
    from decoy_engine.config import post_scan_gate_applies, post_scan_integrity_requested

    _refuse_chunked_stream_unavailable(validated)
    refuse_unchecked_chunked(validated)  # a model ask: the engine's route refusal, by code
    # The gate applies for a relationship too; only a requested report is refused (the warning
    # below covers the relationship-only outcome).
    if post_scan_gate_applies(validated) and post_scan_integrity_requested(validated):
        raise _ChunkedIntegrityError(_CHUNKED_INTEGRITY_MESSAGE)


def _refuse_chunked_integrity(ctx: RunContext) -> None:
    """Refuse `--chunked` with post-scan integrity before any source is opened or staged.

    The model is validated first so a malformed config still gets its normal validation
    error from the gate. `--duckdb-source` tables get a placeholder file source for this
    check only, because staging has not run and the model requires a source per mask table.
    """
    _refuse_chunked_validators(ctx)
    try:
        flags = ctx.duckdb_flags()
    except DuckDBSourceError:
        return  # staging refuses the flag, before any database is opened
    validated = duckdb_probe_config(ctx.raw, flags)
    if validated is None:
        return
    _refuse_chunked_integrity_requested(validated)


def _refuse_chunked_subset(ctx: RunContext) -> None:
    """Refuse `--chunked` with a `subset:` block before any source is opened.

    The chunked engine cannot apply the block, and the CLI never strips it (`--no-subset`
    included), so the refusal is the engine's own `config.subset_run_unsupported`, raised here
    as the same exception type the engine's entry guard raises. The text is fixed.
    """
    from decoy_engine import PipelineValidationError, reasons

    if isinstance(ctx.raw, dict) and ctx.raw.get("subset") is not None:
        raise PipelineValidationError(
            "subset: is not supported with --chunked; run without --chunked to apply it",
            path="subset",
            code=reasons.config.SUBSET_RUN_UNSUPPORTED,
        )


def _refuse_chunked_validators(ctx: RunContext) -> None:
    """Refuse `--chunked` with a `validators:` block before any output opens.

    The chunked path streams each table without a validation session, so a failing check would
    publish its rows and never show on the card. The text is fixed and names no value.
    """
    if isinstance(ctx.raw, dict) and ctx.raw.get("validators"):
        from decoy_engine.safe_output import SafeText

        raise UsageRefusal(
            SafeText.const(
                "validators: is not supported with --chunked; run without --chunked to apply it"
            )
        )


def _check_chunked_tables(config_dict: dict) -> None:
    """The config-only chunked checks: stream admission, post-scan integrity, quarantine, target
    formats, then the engine's per mask table.

    `_prepare` refuses integrity before staging from a probe of the raw config. The check
    here reads the config that will run, so an input the probe could not judge still stops.
    """
    _refuse_chunked_integrity_requested(config_dict)
    if quarantine_enabled(config_dict):
        raise _ChunkedQuarantineError(
            fallback_text(
                "--chunked does not support quarantine (quarantine.enabled is true). "
                "Run without --chunked, or turn quarantine off."
            )
        )
    check_target_formats(config_dict, chunked=True)
    from decoy_engine import get_default_registry
    from decoy_engine.execution import check_chunked_compatibility

    registry = get_default_registry()
    for entry in config_dict.get("tables") or []:
        if isinstance(entry, dict) and entry.get("columns"):
            check_chunked_compatibility(config_dict, table=entry["name"], registry=registry)


def _note_chunked_key_check_skipped(ctx: RunContext) -> None:
    """Warn and record that a chunked run does not check its declared relationships.

    Interim: the chunked route has no key check yet, and refusing every config with
    relationships would break chunked runs that work today. Remove this with the key check
    on the chunked route.
    """
    from decoy_engine.config import post_scan_gate_applies, post_scan_integrity_requested

    gated = post_scan_gate_applies(ctx.config_dict)
    if not gated or post_scan_integrity_requested(ctx.config_dict):
        return  # an ungated config has no key check to skip; a requested report was refused
    message = (
        "--chunked does not run the relationship key check. "
        "Run without --chunked to check the declared relationships."
    )
    ctx.add_cli_warning("chunked_key_check_not_run", message)


def _require_local_io_endpoints(config_dict: dict) -> None:
    """Refuse a config whose `sources`/`targets` declare an s3 or gcs
    endpoint before any data is read or the engine is invoked.

    The helpers below (`_load_sources_from_config`,
    `_load_chunked_sources`) only read and write local files; they would skip a
    cloud entry and report success with that table's output dropped. They
    are shared by `decoy run` and the `decoy.mask()` library API, so the
    refusal lives here, at the I/O layer every entry point goes through,
    rather than in one command's body where another caller could bypass it
    (a cloud source would then fail late, as an ImportError from the
    engine's profiler when [cloud] is absent). Each helper calls this
    itself, so a helper reached without the others still refuses.

    `check_cloud_endpoints_supported` raises first and unconditionally,
    since installing [cloud] adds the SDK but not a cloud I/O path here.
    `check_cloud_endpoints` (SDK presence) stays second so the install hint
    still applies if cloud I/O is ever wired into these helpers.
    """
    check_cloud_endpoints_supported(config_dict)
    check_cloud_endpoints(config_dict)


def check_before_read(
    config_dict: dict, base_dir: Path, *, chunked: bool
) -> "PreparedDeclaredSources | None":
    """Every refusal that reads no row, in one place, before the first source read.

    Holds, in order: the s3/gcs endpoint check; on a chunked run the config-only chunked
    checks; then the target format check (plain run) and the declared-source check. Both kinds
    of run get back the `PreparedDeclaredSources` capability, which the source loaders take so
    each source header is read once.
    """
    _require_local_io_endpoints(config_dict)
    check_geo_extra(config_dict)
    if chunked:
        _check_chunked_tables(config_dict)
    else:
        check_target_formats(config_dict, chunked=False)
    return prepared_sources(config_dict, base_dir=base_dir)


def _load_sources_from_config(
    config_dict: dict,
    base_dir: Path,
    *,
    lazy: bool = False,
    prepared: "PreparedDeclaredSources | None" = None,
) -> dict:
    """Read each `sources[table]` into a `dict[str, pa.Table]`.

    With `lazy=True` (a plain `decoy run`) each source the engine has a lazy backend for comes
    back as that `LazySource` instead, and `run_pipeline(resident_fallback=True)` reads whole
    the ones it cannot keep lazy. `tokenize` and `mask()` keep the default and get tables.

    Reads each source by its declared `format` (csv, parquet, fixed_width).
    Sources without a `path` field are skipped (the engine treats absent tables as empty, but
    the mask spine will error on a missing source if the plan needs it;
    leave that error to the engine layer).

    Checks targets as well as sources (via `_require_local_io_endpoints`):
    this is the first I/O step on every non-chunked path, so an s3/gcs
    target is refused here, before the engine runs, not after the masking
    work is done and the sink finds nowhere to put it. A target whose declared
    format contradicts its suffix is refused here too, before the first read.

    With `prepared` (the capability `check_before_read` returned) the checks already ran and
    are not repeated. Without it the loader runs them itself, so a caller that skips
    `check_before_read` still refuses.
    """
    if prepared is None:
        check_before_read(config_dict, base_dir, chunked=False)

    out: dict[str, Any] = {}
    sources = declared_sources(config_dict)
    candidates = lazy_sources(config_dict, base_dir) if lazy else {}
    for table_name, src in sources.items():
        if not _native_gate.source_is_materialized(src):
            continue
        out[table_name] = (
            candidates[table_name]
            if table_name in candidates
            else read_source(table_name, src, base_dir)
        )
    return out


def targeted_tables(config_dict: dict) -> frozenset[str]:
    """The mask tables a `--chunked` run reads, masks and writes: a table with columns, a source
    path and a file target. Any other table is skipped before masking, as it always was."""
    sources = config_dict.get("sources")
    targets = config_dict.get("targets")
    if not isinstance(sources, dict) or not isinstance(targets, dict):
        return frozenset()
    return frozenset(
        entry["name"]
        for entry in config_dict.get("tables") or []
        if isinstance(entry, dict)
        and entry.get("columns")
        and isinstance(entry.get("name"), str)
        and _native_gate.source_is_materialized(sources.get(entry["name"]))
        and declared_file_path(targets.get(entry["name"])) is not None
    )


CHUNKED_NOT_LAZY = "chunked_source_not_lazy"


def _load_chunked_sources(
    config_dict: dict, base_dir: Path, prepared: "PreparedDeclaredSources"
) -> dict:
    """The lazy source of every table a `--chunked` run streams, and nothing else.

    A table with no lazy candidate is refused before `read_source` runs for any table, so a
    strict stream never falls back to a whole read. `prepared` is the declared-source check
    `check_before_read` already ran: holding it proves no reader exists before it.
    """
    del prepared  # a capability, not data: its existence is the check
    streamed = targeted_tables(config_dict)
    candidates = lazy_sources(config_dict, base_dir)
    for table in sorted(streamed):
        if table not in candidates:
            from decoy_engine.safe_output import SafeText

            raise UsageRefusal(
                SafeText.literal_template(
                    "--chunked cannot stream the source of table '{table}': this source has no "
                    "streaming reader. Run without --chunked.",
                    texts={"table": name_text(table)},
                ),
                code=CHUNKED_NOT_LAZY,
            )
    return {table: candidates[table] for table in sorted(streamed)}


def _stream_kwargs(ctx: RunContext) -> dict[str, Any]:
    """The `run_pipeline` kwargs that make `--chunked` the strict stream: the engine refuses,
    before any row is read, a job it cannot stream."""
    if not ctx.chunked:
        return {}
    return {
        "execution_mode": "stream",
        "chunk_size_rows": ctx.chunk_size or DEFAULT_CHUNK_SIZE,
        "stream_tables": targeted_tables(ctx.config_dict),
    }


def pipeline_kwargs(ctx: RunContext) -> dict[str, Any]:
    """The `run_pipeline` keywords a run and its plan share, so the plan is the plan the run
    starts from. The run adds progress, the quarantine slot and the real sink; both calls name
    `base_dir` themselves (the G-BASE-DIR sentry reads the keyword at the call site)."""
    from decoy_engine import RunTuning

    kwargs: dict[str, Any] = dict(
        engine_version=ctx.engine_version,
        derive_key=ctx.resolver,
        instance_default_locale=(ctx.config_dict.get("global_settings") or {}).get(
            "default_locale"
        ),
        vault_writer=ctx.vault_writer,
        # The config's `subset:` block stays as written; `--no-subset` only tells the
        # engine to leave it unapplied.
        subset_request=subset_request(ctx),
        fidelity_report=ctx.fidelity,
        post_validation=ctx.post_validation,
        post_validation_enforce=ctx.check_output_enforce,
        tuning=RunTuning(resident_fallback=True, **_native_gate.tuning_fields(ctx.gate_result)),
        **_resources.run_pipeline_kwargs(ctx._res),
        **_stream_kwargs(ctx),
    )
    if ctx.key_provider is not None:
        kwargs["key_provider"] = ctx.key_provider
    return kwargs


def memory_notice(ctx: RunContext) -> Callable[[object], None]:
    """The run's consumer of the memory notice: print it as it arrives, and record it once as a
    warning of the run, so a run that then fails still carries it. `--quiet` silences the line,
    not the record."""
    show = memory_fit_notice(ctx.state)

    def on_event(event: object) -> None:
        show(event)
        said = memory_event_text(event)
        if said is None:
            return
        from decoy_engine.reasons.route import MEMORY_MAY_NOT_FIT

        if all(w["code"] != MEMORY_MAY_NOT_FIT for w in ctx._cli_warnings):
            ctx.add_cli_warning(MEMORY_MAY_NOT_FIT, said)

    return on_event


def explain(ctx: RunContext) -> PlanView:
    """Plan the run the same call `execute` makes and return the engine's `RoutePlan`.

    Nothing runs and nothing is written: no layout, no sink, no progress and no quarantine slot.
    The planner reads the sink for its kind only, so it gets the planning stand-in exactly when
    the run would pass its real sink."""
    from decoy_engine import explain_pipeline

    return explain_pipeline(
        resolved_source_config(ctx.config_dict, ctx.config.parent),
        ctx.sources,
        base_dir=ctx.config.parent,
        **({} if sink_unused_reason(ctx) is not None else {"sink": TargetSink.for_planning()}),
        **pipeline_kwargs(ctx),
    )


def execute(ctx: RunContext) -> None:
    """Run the one pipeline call (`--chunked` adds the strict stream) and record what the tail
    reports."""
    # After the gate and before the first write, open the run folder, claim and `out/`.
    # A fixed `--out-dir` was already opened before prepare could read a source.
    if ctx.layout is None:
        ctx.layout = open_run_layout(
            ctx.config,
            ctx.config_dict,
            ctx.invocation_id,
            selected=None if ctx.pipeline is None else ctx.pipeline.project,
            given_as=ctx.given_as,
            only_member=ctx.only_member,
        )
    layout = ctx.layout
    ctx.execution_started = True
    # Before the first write: a crashed batch's journal is recovered or refused,
    # the stage is opened, and a quarantine file is a reserved slot.
    sink = ctx._sink = open_sink(ctx)
    from decoy_engine import run_pipeline

    ctx._post_scan_file = report_file(ctx.integrity_out, layout, ctx.config_dict, ctx.config)
    with ExitStack():
        result = run_pipeline(
            resolved_source_config(ctx.config_dict, ctx.config.parent),
            ctx.sources,
            base_dir=ctx.config.parent,
            # The engine reads whole each lazy candidate it cannot keep lazy (vault, declared
            # casting, relationship jobs without a bounded route, gated transforms).
            **_progress.run_pipeline_kwargs(run_pipeline, ctx.progress),
            quarantine_path=sink.place_quarantine(ctx.config_dict),
            # The decision is recorded here, after `place_quarantine` above: a refusal there
            # means the engine got no sink, and the result must not say `used`.
            **({} if (target := open_target_sink(ctx)) is None else {"sink": target}),
            **pipeline_kwargs(ctx),
            **stop_signals.before_call(),  # last: a stop may have been lost
        )
        ctx._set_aside = rows_set_aside(ctx.config_dict, result)  # before anything can fail
        ctx._emptied = emptied_cells(result.quality_metrics)
        # Before the vault, the quarantine file and the first table: a declared table neither
        # returned nor streamed refuses the run with nothing published.
        refuse_missing_targets(
            ctx.config_dict, result.outputs, () if target is None else target.rows_written()
        )
        ctx._execution = result = shown_notice_names(result)
        # `--chunked` never printed this notice: its Route line already names the backend that
        # ran (`chunked (python)` when no kernel ran), and the docs promise that.
        notice = (
            None if ctx.chunked else _native_gate.fallback_notice(result, intent=ctx.native_intent)
        )
        if notice is not None and ctx.state.mode is not OutputMode.quiet:
            ctx.state.err_console.print(
                warn("warning:"), notice, markup=False, highlight=False, soft_wrap=True
            )
        ctx._subset_metrics = result.quality_metrics.get("subset")
        ctx._post_scan = run_report(ctx.config_dict, result.quality_metrics)
        ctx._native_route = _native_gate.classify_route(result.quality_metrics)
        # Stage 2 (approach 2): assert --native's compiled-kernel
        # evidence BEFORE the first write on this path. A no-op for
        # default/--no-native intent.
        _native_gate.post_run_verify(intent=ctx.native_intent, route=ctx._native_route)
        # The vault is durable BEFORE any output is published: masked output whose
        # vault was lost can never be reversed. Kind R hands it to the stage (rule V).
        if ctx.vault_writer is not None:

            def commit_vault() -> None:
                _commit_vault(ctx.vault_writer, ctx.vault)

            sink.attach_vault(ctx.vault_writer, ctx.vault, commit_vault)
        _require_local_io_endpoints(ctx.config_dict)
        sink.settle_quarantine(result.quality_metrics)
        if target is not None:
            target.stage_resident(result.outputs)
        else:
            sink.write_outputs(ctx.config_dict, result.outputs, ctx._published)
    # A pass-through run holds its staged tables and quarantine until `deliver` decides.
    record_rows(ctx, result, target)
    # S5: capture the quality metrics so the tail can render the
    # requested report sections and apply the enforce -> EXIT_FINDINGS
    # mapping. The mask has already succeeded and its outputs are
    # written above; enforce only changes the EXIT CODE, never whether
    # output is produced (plan P1-2 -- the engine never fails the job).
    if ctx._report_flags:
        ctx._report_quality_metrics = dict(result.quality_metrics)
    ctx._ev_timings = result.timings
    ctx._ev_engine_warnings = result.warnings
    _deliver(ctx)


def execute_preview(ctx: RunContext) -> None:
    """Run the scaled generate pipeline and keep its sampled rows. Nothing is written."""
    from decoy_engine import RunTuning, run_pipeline
    from decoy_engine.generation import generation_order

    assert ctx.rows is not None
    instance_locale = (ctx.config_dict.get("global_settings") or {}).get("default_locale")
    result = run_pipeline(
        resolved_source_config(ctx.config_dict, ctx.config.parent),
        {},
        engine_version=ctx.engine_version,
        derive_key=ctx.resolver,
        instance_default_locale=instance_locale,
        base_dir=ctx.config.parent,
        **_progress.run_pipeline_kwargs(run_pipeline, ctx.progress),
        # No layout here and nothing is written: `refuse_preview` rejects an enabled quarantine.
        quarantine_path=None,
        tuning=RunTuning(**_native_gate.tuning_fields(ctx.gate_result)),
        **_resources.run_pipeline_kwargs(ctx._res),
        **stop_signals.before_call(),
    )
    ctx._execution = result
    order = [name for name, _parents in generation_order(ctx.config_dict)]
    ctx._preview_tables = gen.sample_tables(result.outputs, order, ctx.rows)
    ctx._ev_engine_warnings = result.warnings
