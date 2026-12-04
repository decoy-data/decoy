"""How `decoy run` executes: the chunked and plain branches, and the source and target I/O."""

from collections.abc import Iterator
from contextlib import ExitStack
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from decoy import _native_gate, _resources
from decoy.cli import gen
from decoy.cli.extras import check_cloud_endpoints, check_cloud_endpoints_supported
from decoy.cli.io import (
    DeliverySink,
    DuckDBSourceError,
    Ledger,
    check_target_formats,
    duckdb_probe_config,
    iter_source_chunks,
    lazy_sources,
    open_run_layout,
    parquet_schema,
    parse_flags,
    prepared_sources,
    quarantine_enabled,
    read_source,
    refuse_missing_targets,
    refuse_unchecked_chunked,
    report_file,
    resolve_target_format,
    resolved_source_config,
    run_report,
    source_schema_and_chunks,
    table_records,
)
from decoy.cli.io import (
    resolve_path as _resolve_path,
)
from decoy.cli.run import _progress
from decoy.cli.run._context import DEFAULT_CHUNK_SIZE, RunContext, UsageRefusal, subset_request
from decoy.cli.run._deliver import deliver as _deliver
from decoy.cli.run._deliver import open_sink
from decoy.cli.run._sink_policy import open_target_sink, record_rows
from decoy.cli.run._value_free import _no_close, _value_free, _value_free_failure
from decoy.cli.run._vault import _commit_vault
from decoy.ui.output import OutputMode
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy.cli.io import PreparedDeclaredSources


class _ChunkedGenerateError(Exception):
    """--chunked with a generate-table config; user error (exits EXIT_USAGE)."""


class _ChunkedFixedWidthError(Exception):
    """--chunked with a fixed_width source; user error (exits EXIT_USAGE)."""


class _ChunkedQuarantineError(Exception):
    """--chunked with quarantine enabled; user error (exits EXIT_USAGE).

    The chunked path streams through `run_mask_chunked`, which takes no quarantine
    path, so the rows quarantine would hold are never written there. Refused before any
    source is read rather than run without the quarantine the config asks for.
    """


class _ChunkedIntegrityError(Exception):
    """--chunked with post-scan integrity requested; user error (exits EXIT_USAGE).

    The chunked path never runs the relationship key check, so a config that asks for it is
    refused before any source is read rather than run unchecked.
    """


class _ChunkedReportFlagError(Exception):
    """--chunked combined with a report flag (--explain-plan / --fidelity /
    --post-validate[-enforce]); user error (exits EXIT_USAGE).

    S5 (2026-10-23): the four report flags surface fields of the non-chunked
    `run_pipeline`'s `ExecutionResult.quality_metrics`. The `--chunked` path
    (`_run_chunked_mask`) streams mask-only and returns no `ExecutionResult`,
    so there is nothing to read those fields off. Reject the combination
    loudly rather than silently dropping the requested report (plan P2-3)."""


def _run_chunked_mask(
    config_dict: dict,
    base_dir: Path,
    chunk_size: int,
    sink: DeliverySink,
    key_provider=None,
    ledger: Ledger | None = None,
    *,
    evidence: list | None = None,
    pandas_only: bool = False,
) -> dict[str, Path | None]:
    """WS4 chunked mask path: stream each mask table's source through
    `decoy_engine.run_mask_chunked`, writing output per chunk. The engine runs compiled
    kernels when the whole table admits and a companion is installed, and the pandas
    oracle otherwise; it fixes one Arrow type per column for the whole call and carries
    passthrough columns from the source, so a column keeps its source type in every chunk.

    `evidence` receives one `NativeRouteEvidence` per table, which `classify_route` reads
    after the streams are exhausted to label what ran. `pandas_only` (`--no-native`) runs
    every table on the oracle leg with no carry.

    The engine's `check_chunked_compatibility` rejects anything that is
    not value-keyed (PlanCompileError -> EXIT_USAGE via the H10 typed
    dispatch). A CSV source reads every column as a string, so a chunked run on one is
    byte-identical to a plain run for CSV targets. A Parquet source keeps its types in
    full on a chunked run; a plain run keeps them once the CLI pins an engine with the
    untouched-column fix (engine #770), and before that widens a nullable integer. A
    Parquet target's file bytes are stable for a fixed (chunk_size, pyarrow version) but
    not across chunk sizes, because each chunk writes one row group.

    Formats: CSV and parquet, on either side independently. The source
    reader and the writer follow the declared `format` of the source and the
    target. Parquet reads stream via ParquetFile.iter_batches; CSV reads keep
    the dtype=str contract of the plain path, so a csv -> parquet run
    produces an all-string schema.

    Returns table name to the path actually published, or None for a table whose empty CSV
    source published nothing. `ledger` gets each published path as its writer publishes it,
    so a later table's failure keeps the earlier entries."""
    _require_local_io_endpoints(config_dict)
    check_target_formats(config_dict, chunked=True)
    # No reader or iterator exists until every source column is declared.
    prepared_sources(config_dict, base_dir=base_dir)

    sources = config_dict.get("sources") or {}
    targets = config_dict.get("targets") or {}
    published: dict[str, Path | None] = {}
    ledger = Ledger() if ledger is None else ledger
    # A bad chunk in any target (a type outside the CSV allowlist, a schema change) publishes
    # none: the targets are staged, and `publish_tables` runs only after every stream is done.
    with ExitStack() as staged:
        for table_entry in config_dict.get("tables") or []:
            if not isinstance(table_entry, dict) or not table_entry.get("columns"):
                continue
            name = table_entry.get("name")
            assert isinstance(name, str)  # pydantic guarantees a str table name
            src_spec = sources.get(name) if isinstance(sources, dict) else None
            tgt_spec = targets.get(name) if isinstance(targets, dict) else None
            if not isinstance(src_spec, dict) or not isinstance(src_spec.get("path"), str):
                continue
            if not isinstance(tgt_spec, dict) or not isinstance(tgt_spec.get("path"), str):
                continue
            src_path = _resolve_path(src_spec["path"], base_dir)
            empty = (
                partial(parquet_schema, src_path) if src_spec.get("format") == "parquet" else None
            )
            stream = _masked_chunks(
                name,
                src_spec,
                config_dict,
                base_dir,
                chunk_size,
                key_provider,
                evidence=evidence,
                pandas_only=pandas_only,
            )
            # A refusal unwinds this stack, so every stream it opened is closed with it.
            staged.callback(getattr(stream, "close", _no_close))
            published[name] = sink.write_chunked(
                stream,
                resolve_target_format(name, tgt_spec),
                tgt_spec["path"],
                name,
                empty_schema=empty,
                ledger=ledger,
            )
    sink.publish_tables(ledger, targets)
    return published


@cache
def _pandas_only_adapter_type() -> type:
    """The pandas adapter as a subclass, built on first use so the engine import stays lazy.

    `run_mask_chunked` runs a table on the oracle leg with no carry when the adapter is not
    exactly `PandasExecutionAdapter` (engine `_dispatch.py` and `_chunked_carry.py`), which is
    how `--no-native` turns every compiled kernel off. The engine pins that rule in its
    compatibility contract.
    """
    from decoy_engine import PandasExecutionAdapter

    class _PandasOnlyAdapter(PandasExecutionAdapter):
        pass

    return _PandasOnlyAdapter


def _masked_chunks(
    name: str,
    src_spec: dict,
    config_dict: dict,
    base_dir: Path,
    chunk_size: int,
    key_provider,
    *,
    evidence: list | None = None,
    pandas_only: bool = False,
) -> Iterator[Any]:
    """The one factory of a chunked table's masked stream."""
    from decoy_engine import __version__ as engine_version
    from decoy_engine import run_mask_chunked

    # The factory is the one place a chunked source is opened, so it carries its own gate: no
    # reader exists until every declared source column is checked (G-ONE-DECLARED-READ).
    prepared_sources(config_dict, base_dir=base_dir)
    failure: Exception | None = None
    try:
        # Opening the reader and taking the source schema fail on a source cell here: a csv
        # reads its whole first chunk before the engine starts.
        chunks = iter_source_chunks(name, src_spec, base_dir, chunk_size)
        # `run_mask_chunked` takes no source schema; the reader gives the chunks and the empty
        # Parquet schema, so the call stays.
        _source_schema, chunks = source_schema_and_chunks(name, src_spec, base_dir, chunks)
    except Exception as exc:
        failure = _value_free_failure(exc, reading=True)
        if failure is None:
            raise
    if failure is not None:
        raise failure
    try:
        # The first chunk is profiled when the engine is called, so it can fail right here.
        stream = run_mask_chunked(
            resolved_source_config(config_dict, base_dir),
            _value_free(chunks, reading=True),
            table=name,
            engine_version=engine_version,
            key_provider=key_provider,
            route_evidence_sink=evidence,
            adapter=_pandas_only_adapter_type()() if pandas_only else None,
            # Engine 0.28.7 defaults this to the usable cores. A chunked run keeps one thread.
            native_threads=1,
        )
    except Exception as exc:
        failure = _value_free_failure(exc)
        if failure is None:
            raise
    if failure is not None:
        raise failure
    return _value_free(stream)


_CHUNKED_INTEGRITY_MESSAGE = (
    "--chunked does not support post-scan integrity (post_scan.integrity is true). "
    "Run without --chunked, or turn post_scan.integrity off."
)


def _refuse_chunked_integrity_requested(validated: dict) -> None:
    """Raise when a validated config asks for post-scan integrity on the chunked route."""
    from decoy_engine.config import post_scan_gate_applies, post_scan_integrity_requested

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
        flags = parse_flags(ctx.duckdb_source)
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
        raise UsageRefusal(
            "validators: is not supported with --chunked; run without --chunked to apply it"
        )


def _check_chunked_tables(config_dict: dict) -> None:
    """The config-only chunked checks: post-scan integrity, quarantine, target formats, then
    the engine's per mask table.

    `_prepare` refuses integrity before staging from a probe of the raw config. The check
    here reads the config that will run, so an input the probe could not judge still stops.
    """
    _refuse_chunked_integrity_requested(config_dict)
    if quarantine_enabled(config_dict):
        raise _ChunkedQuarantineError(
            "--chunked does not support quarantine (quarantine.enabled is true). "
            "Run without --chunked, or turn quarantine off."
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
    `_run_chunked_mask`) only read and write local files; they would skip a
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
    checks; on a plain run the target format check and the declared-source check. A plain run
    gets back the `PreparedDeclaredSources` capability, which `_load_sources_from_config`
    takes so each source header is read once. A chunked run gets `None`.
    """
    _require_local_io_endpoints(config_dict)
    if chunked:
        _check_chunked_tables(config_dict)
        return None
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
    sources = config_dict.get("sources") or {}
    if not isinstance(sources, dict):
        return out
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


def execute(ctx: RunContext) -> None:
    """Run the pipeline on the chunked or plain branch and record what the tail reports."""
    # After the gate and before the first write, open the run folder, claim and `out/`.
    # A fixed `--out-dir` was already opened before prepare could read a source.
    if ctx.layout is None:
        ctx.layout = open_run_layout(ctx.config, ctx.config_dict, ctx.invocation_id)
    layout = ctx.layout
    ctx.execution_started = True
    # Before the first write, on both routes: a crashed batch's journal is recovered or refused,
    # the stage is opened, and a quarantine file is a reserved slot.
    sink = ctx._sink = open_sink(ctx)
    if ctx.chunked:
        chunked_evidence: list = []
        _chunk_paths = _run_chunked_mask(
            ctx.config_dict,
            ctx.config.parent,
            ctx.chunk_size or DEFAULT_CHUNK_SIZE,
            sink,
            ctx.key_provider,
            ctx._published,
            evidence=chunked_evidence,
            pandas_only=not ctx.gate_result.unified_slice_enabled,
        )
        ctx._table_records = table_records(
            dict.fromkeys(_chunk_paths), sink.final_paths() or ctx._published
        )
        # Every stream is exhausted here, so the engine's executed flags are final.
        ctx._native_route = _native_gate.classify_route(
            chunked=True,
            any_generate=ctx.any_generate,
            quality_metrics=None,
            chunked_evidence=chunked_evidence,
        )
        _deliver(ctx)
    else:
        from decoy_engine import run_pipeline

        _key_kwargs = {} if ctx.key_provider is None else {"key_provider": ctx.key_provider}
        instance_locale = (ctx.config_dict.get("global_settings") or {}).get("default_locale")
        _report_kwargs = {
            "explain_plan": ctx.explain_plan,
            "fidelity_report": ctx.fidelity,
            "post_validation": ctx.post_validation,
            "post_validation_enforce": ctx.post_validate_enforce,
        }
        ctx._post_scan_file = report_file(ctx.integrity_out, layout, ctx.config_dict, ctx.config)
        with ExitStack():
            target = open_target_sink(ctx)
            result = run_pipeline(
                resolved_source_config(ctx.config_dict, ctx.config.parent),
                ctx.sources,
                engine_version=ctx.engine_version,
                derive_key=ctx.resolver,
                instance_default_locale=instance_locale,
                vault_writer=ctx.vault_writer,
                base_dir=ctx.config.parent,
                # The engine reads whole each lazy candidate it cannot keep lazy (vault, declared
                # casting, relationship jobs without a bounded route, gated transforms).
                resident_fallback=True,
                **_progress.run_pipeline_kwargs(run_pipeline, ctx.progress),
                quarantine_path=sink.place_quarantine(ctx.config_dict),
                # The config's `subset:` block stays as written; `--no-subset` only tells the
                # engine to leave it unapplied.
                subset_request=subset_request(ctx),
                **({} if target is None else {"sink": target}),
                **_key_kwargs,
                **_report_kwargs,
                **_native_gate.run_pipeline_kwargs(ctx.gate_result),
                **_resources.run_pipeline_kwargs(ctx._res),
            )
            # Before the vault, the quarantine file and the first table: a declared table neither
            # returned nor streamed refuses the run with nothing published.
            refuse_missing_targets(
                ctx.config_dict, result.outputs, () if target is None else target.rows_written()
            )
            ctx._execution = result
            notice = _native_gate.fallback_notice(result, intent=ctx.native_intent)
            if notice is not None and ctx.state.mode is not OutputMode.quiet:
                ctx.state.err_console.print(
                    warn("warning:"), notice, markup=False, highlight=False, soft_wrap=True
                )
            ctx._subset_metrics = result.quality_metrics.get("subset")
            ctx._post_scan = run_report(ctx.config_dict, result.quality_metrics)
            ctx._native_route = _native_gate.classify_route(
                chunked=False,
                any_generate=ctx.any_generate,
                quality_metrics=result.quality_metrics,
            )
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
        # The tables are final (a pass-through run published its staged files as the stack
        # exited), so the quarantine file goes out last.
        sink.publish_tables(ctx._published, ctx.config_dict.get("targets") or ())
        sink.publish_quarantine_after_tables()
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
    from decoy_engine import run_pipeline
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
        **_resources.run_pipeline_kwargs(ctx._res),
    )
    ctx._execution = result
    order = [name for name, _parents in generation_order(ctx.config_dict)]
    ctx._preview_tables = gen.sample_tables(result.outputs, order, ctx.rows)
    ctx._ev_engine_warnings = result.warnings
