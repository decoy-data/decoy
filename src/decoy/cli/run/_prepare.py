"""Pre-run checks and admission for `decoy run`: everything from the config read to the
vault writer, before any row is masked."""

from __future__ import annotations

import contextlib
import errno
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rich.text import Text

from decoy import _mask_secret, _native_gate, _resources
from decoy._config_file import read_config_bytes
from decoy._safe_messages import SafeMessageError, fallback_text, joined, name_text
from decoy._safe_slots import count_slot
from decoy.cli import gen
from decoy.cli.gate import (
    GateFinding,
    GateRoute,
    PreRunCheckError,
    check_before_run,
    check_config_before_admit,
    check_endpoints_before_admit,
    check_static_before_acquire,
    early_schema_findings,
    layout_findings,
    parse_pipeline_yaml,
)
from decoy.cli.io import (
    DuckDBSourceError,
    OutputPlacement,
    acquire_relation,
    check_declared_before_acquire,
    config_sha256,
    duckdb_probe_raw,
    parse_flags,
    preflight_detectors,
    quarantine_enabled,
    replaced_source,
    split_namespace_warnings,
)
from decoy.cli.run._context import RunContext, UsageRefusal, output_placement
from decoy.cli.run._execute import (
    _ChunkedGenerateError,
    _load_chunked_sources,
    _load_sources_from_config,
    _note_chunked_key_check_skipped,
    _refuse_chunked_integrity,
    _refuse_chunked_subset,
    _require_local_io_endpoints,
    check_before_read,
)
from decoy.cli.run._pre_scan import run_pre_scan
from decoy.cli.run._vault import (
    _VaultUsageError,
    refuse_existing_vault,
)
from decoy.ui.output import OutputMode
from decoy.ui.theme import hint, warn

if TYPE_CHECKING:
    pass


class _MaskSecretUsageError(SafeMessageError):
    """A refused mask secret setting (`--mask-secret` with `mask_secret_ref`, or a bad reference);
    user error (exits EXIT_INPUT).

    Takes typed text, or one of the fixed sentences of `decoy._mask_secret`, which is kept as the
    fallback the run prints when there is no typed text."""

    def __init__(self, problem: object) -> None:
        if isinstance(problem, str):
            # `fallback` checks that it is one of the CLI's fixed sentences.
            super().__init__(lambda: None, fallback=problem)
        else:
            super().__init__(problem, site="mask_secret.usage")


def _load_raw_config(
    config_path: Path,
) -> tuple[object, list[GateFinding], Exception | None, str | None]:
    """The run path's single read and parse of the pipeline file, through the gate's parser.

    Returns `(raw, findings, read_error, sha256)`: `findings` holds a syntax error in the file (the run
    refuses it before any work), as do a non-UTF-8, empty or non-mapping file; `read_error` an
    unreadable file (an `OSError`, a runtime error); `sha256` hashes the bytes parsed.
    """
    try:
        data = read_config_bytes(config_path)
        pipeline, findings = parse_pipeline_yaml(config_path, data)
    except OSError as exc:
        return None, [], exc, None
    raw = pipeline.config if pipeline is not None else None
    return raw, findings, None, config_sha256(data)


def _detect_mode(raw_cfg: dict | None) -> str | None:
    """Infer mode from the YAML's tables, or return None if not determinable.

    FC-1 (2026-06-02) dropped the top-level `mode:` field; the engine now
    infers per-table kind from `columns` (mask) vs `generate_columns`
    (generate) presence. This helper picks one label for the spinner / the
    JSON envelope's `mode` field: returns "generate" iff EVERY table is
    generate-kind; "mask" iff at least one mask-kind table is present
    (mixed configs label as "mask" because the mask back-half is the
    workflow that touches the operator's source data). The choke-point
    validator still rejects malformed configs.
    """
    if not isinstance(raw_cfg, dict):
        return None
    tables = raw_cfg.get("tables") or []
    if not isinstance(tables, list):
        return None
    has_mask = any(isinstance(t, dict) and t.get("columns") for t in tables)
    has_gen = any(isinstance(t, dict) and t.get("generate_columns") for t in tables)
    if has_mask:
        return "mask"
    if has_gen:
        return "generate"
    return None


def _has_kind(raw_cfg: dict | None, field: str) -> bool:
    """Whether any table of the raw config declares `field` (`columns` is a mask table,
    `generate_columns` a generate table)."""
    tables = raw_cfg.get("tables") if isinstance(raw_cfg, dict) else None
    if not isinstance(tables, list):
        return False
    # A mask table is declared by the `columns` key even when the list is empty; a generate
    # table needs at least one `generate_columns` entry.
    if field == "columns":
        return any(isinstance(t, dict) and field in t for t in tables)
    return any(isinstance(t, dict) and t.get(field) for t in tables)


def _refuse_fidelity_without_mask(raw_cfg: dict) -> None:
    """Exit 1 before any engine call when `--fidelity` is given and no table is a mask table.

    A config with no tables at all is left to the normal config check.
    """
    if not raw_cfg.get("tables"):
        return
    from decoy_engine.safe_output import SafeText

    raise UsageRefusal(
        SafeText.const(
            "--fidelity scores mask tables and this pipeline has none. Score generated tables "
            "with: decoy report fidelity <source.csv> <synthetic.csv> --generate"
        )
    )


def refuse_preview(ctx: RunContext) -> None:
    """Exit 1 before any engine call when `--rows` cannot run: a bad size or a mask table.

    A flag that writes or reports is refused earlier, by the flag-rule table. Names tables only."""
    from decoy_engine.safe_output import SafeText

    assert ctx.rows is not None
    text = gen.refusal(ctx.rows, _has_kind(ctx.raw_cfg, "columns"))
    if text is not None:
        raise UsageRefusal(text)
    if quarantine_enabled(ctx.raw_cfg):
        raise UsageRefusal(
            SafeText.const(
                "--rows previews write nothing, so they cannot run with quarantine enabled. "
                "Turn quarantine off in the config to preview."
            )
        )


def refuse_sample(ctx: RunContext) -> None:
    """Exit 1 before any engine call when `--sample` cannot run: a size outside the engine's
    range, `--sample-root` beside a `subset:` block, or a generated parent of a masked child.

    A flag that writes elsewhere, and `--sample-root` without `--sample`, are refused earlier by
    the flag-rule table. Names flags and tables only."""
    from decoy_engine.safe_output import SafeText
    from decoy_engine.subset import SAMPLE_ROWS_MAX, SAMPLE_ROWS_MIN, sample_refusal_edge

    assert ctx.sample is not None
    if not SAMPLE_ROWS_MIN <= ctx.sample <= SAMPLE_ROWS_MAX:
        raise UsageRefusal(
            SafeText.literal_template(
                "--sample takes a whole number from {low} to {high}.",
                counts={"low": count_slot(SAMPLE_ROWS_MIN), "high": count_slot(SAMPLE_ROWS_MAX)},
            )
        )
    raw = ctx.raw_cfg
    if ctx.sample_root is not None and not ctx.no_subset and (raw or {}).get("subset") is not None:
        raise UsageRefusal(
            SafeText.const(
                "--sample-root cannot run with a `subset:` block. Add --no-subset to ignore the "
                "block."
            )
        )
    edge = None
    if isinstance(raw, dict):
        # A config the engine cannot read is left to the gate, which names the fault.
        with contextlib.suppress(Exception):
            edge = sample_refusal_edge(raw)
    if edge is not None:
        parent, parent_cols, child, child_cols = edge
        raise UsageRefusal(
            SafeText.literal_template(
                "--sample is refused: a sampled generated parent would orphan the masked child. "
                "Generated parent {parent} ({parent_cols}), masked child {child} ({child_cols}).",
                texts={
                    "parent": name_text(parent),
                    "parent_cols": joined([name_text(c) for c in parent_cols]),
                    "child": name_text(child),
                    "child_cols": joined([name_text(c) for c in child_cols]),
                },
            )
        )


def _guard_mask_secret_ref(raw: object) -> None:
    """DE-02 secret-disclosure ROOT guard: validate the RAW YAML `mask_secret_ref` BEFORE
    PipelineConfig.model_validate(raw). A wrong-type value would raise a Pydantic
    ValidationError echoing `input_value` (the secret) as exit 3. A redacted usage error here
    keeps the value out of Pydantic's diagnostics. YAML-only: the --mask-secret flag is always
    a str from Typer.
    """
    _raw_gs = raw.get("global_settings") if isinstance(raw, dict) else None
    # A non-dict `global_settings` (e.g. a YAML list) is malformed AND
    # could smuggle a mask_secret_ref value nested where the dict-path
    # check below can't see it -- Pydantic would then echo that value in
    # its ValidationError. Reject a present-but-non-mapping
    # global_settings here, with a redacted message, before
    # model_validate ever sees the raw structure.
    if _raw_gs is not None and not isinstance(_raw_gs, dict):
        from decoy.cli.extras import secret_slot_problem

        raise _MaskSecretUsageError(secret_slot_problem(cast("dict", raw)))
    _raw_ref = _raw_gs.get("mask_secret_ref") if isinstance(_raw_gs, dict) else None
    # The raw pre-check (before Pydantic) shares the one shape rule in `decoy._mask_secret`;
    # its text never echoes the value.
    _problem = None if _raw_ref is None else _mask_secret.mask_secret_ref_problem(_raw_ref)
    if _problem is not None:
        raise _MaskSecretUsageError(_problem)


def _refuse_layout_faults(ctx: RunContext) -> None:
    """Raise the gate's own refusal for an output layout fault, before any source is touched.

    Two targets the declarations prove equal raise the engine's schema refusal instead, the
    code `decoy validate` reports for the same config. A config the layout check cannot read is
    left to the gate, which names the fault.
    """
    shared = early_schema_findings(ctx.raw)
    if shared:
        raise PreRunCheckError.from_findings(shared)
    try:
        findings = layout_findings(ctx.config, ctx.raw, output_placement(ctx))
    except Exception:
        return
    if findings:
        raise PreRunCheckError.from_findings(findings)


def prepare_preview(ctx: RunContext) -> None:
    """The `--rows` counterpart of `prepare`: the config guards and the gate on the scaled
    config. No source is read and no vault or key provider is opened, because a preview has
    no mask table."""
    from decoy_engine import __version__ as engine_version

    assert ctx.rows is not None
    ctx.engine_version = engine_version
    if ctx.config_read_error is not None:
        raise ctx.config_read_error
    if ctx.saved_findings:
        raise PreRunCheckError.from_findings(ctx.saved_findings)
    _guard_mask_secret_ref(ctx.raw)
    ctx.config_dict = check_before_run(
        gen.scale_row_counts(ctx.raw, ctx.rows),
        ctx.config,
        GateRoute.PLAIN,
        ctx.state,
        OutputPlacement.preview(),
    )
    ctx.any_generate = True
    # A preview keeps its defaults, except that `--no-native` must reach the engine here too.
    # `--native` is not resolved for a preview (it never refused or required there).
    ctx.native_intent = "disable" if ctx.no_native else "default"
    ctx.gate_result = _native_gate.pre_execution_gate(
        intent=ctx.native_intent, chunked=False, any_generate=True, config_dict=ctx.config_dict
    )
    ctx._res = _resources.resolve(max_memory=ctx.max_memory, threads=ctx.threads)


def prepare(ctx: RunContext, _scopes: contextlib.ExitStack) -> None:
    """Everything between the config read and the first row: the engine import, the config
    guards, `--duckdb-source` staging, the gate, admission and the source load."""
    from decoy_engine import (
        __version__ as engine_version,
    )
    from decoy_engine import run_pipeline  # noqa: F401  (import kept at its original point)

    ctx.engine_version = engine_version

    if ctx.config_read_error is not None:
        raise ctx.config_read_error
    if ctx.saved_findings:
        raise PreRunCheckError.from_findings(ctx.saved_findings)

    _guard_mask_secret_ref(ctx.raw)
    if ctx.chunked:
        _refuse_chunked_subset(ctx)
        _refuse_chunked_integrity(ctx)
    # Layout and vault-path refusals need no source, so they come before DuckDB staging and
    # the source preflight: a source failure must not hide either of them.
    if isinstance(ctx.raw, dict):
        _refuse_layout_faults(ctx)
    if ctx.vault is not None and not ctx.chunked:
        refuse_existing_vault(ctx.vault)

    # The companion requirement comes before anything that reads rows (DuckDB staging, pre-scan,
    # source load), so a refused run touches no data. `--native` with `--no-native` never gets
    # here: the flag-rule table refuses it at parse time.
    ctx.native_intent = "require" if ctx.native else "disable" if ctx.no_native else "default"
    _native_gate.require_companion(intent=ctx.native_intent, opt_out="--no-native")

    admitted = _admit(ctx, _scopes)
    _stage_and_load(ctx, admitted)


@dataclass(frozen=True)
class AdmittedRun:
    """What `_admit` hands to `_stage_and_load`: the parsed `--duckdb-source` flags and the
    run's one key provider. Built in `_admit` only, so a source cannot be touched without it."""

    flags: tuple[Any, ...]
    key_provider: Any
    scopes: contextlib.ExitStack


def _admit(ctx: RunContext, scopes: contextlib.ExitStack) -> AdmittedRun:
    """Admit the mask key once, first, on the effective config, before any source is touched.

    The effective config is the config the run will execute: with `--duckdb-source`, the raw
    config plus a placeholder Parquet source per flagged table. The key refusal therefore wins
    over a later gate or source refusal. The provider is held by `scopes` for the whole run, so
    the vault writer and every engine entry share one read of the secret."""
    flags: tuple[Any, ...] = ()
    effective = ctx.raw
    if ctx.duckdb_source:
        if not isinstance(ctx.raw, dict):
            raise DuckDBSourceError.needs_mapping_config()
        if ctx.raw.get("sources") is not None and not isinstance(ctx.raw["sources"], dict):
            raise DuckDBSourceError.sources_not_mapping()
        # A malformed `tables:` (not a list, or non-string names) skips the flag's membership
        # check and lets PipelineConfig validation report the bad shape.
        raw_tables = ctx.raw.get("tables")
        tables_wellformed = isinstance(raw_tables, list)
        declared = {
            t["name"]
            for t in (raw_tables if tables_wellformed else [])
            if isinstance(t, dict) and isinstance(t.get("name"), str)
        }
        # The flags are parsed once (a syntax error refuses here) and every table is checked
        # against `tables:` before the first database access.
        flags = tuple(parse_flags(ctx.duckdb_source))
        for flag in flags:
            if tables_wellformed and flag.table not in declared:
                raise DuckDBSourceError.table_not_declared()
        effective = duckdb_probe_raw(ctx.raw, list(flags))
    key_provider = None
    if isinstance(effective, dict):
        validated = check_config_before_admit(effective)
        # --mask-secret fills the same `global_settings.mask_secret_ref` slot the YAML can set;
        # one source per run, presence-keyed, never echoed.
        _mask_secret.apply_mask_secret(validated, ctx.mask_secret, error=_MaskSecretUsageError)
        # Held on the context so a refusal at admission names the ref, as every other
        # refusal does (`secret_refusal_text` reads it).
        ctx.config_dict = validated
        check_endpoints_before_admit(validated)
        key_provider = scopes.enter_context(_mask_secret.admitted_key_provider(validated))
    ctx.key_provider = key_provider
    return AdmittedRun(flags, key_provider, scopes)


# The errnos of a filesystem that has no directory locks, as the engine reads a failed `flock`.
_NO_LOCKS = frozenset({errno.ENOLCK, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL})


def _snapshot_folder(scopes: contextlib.ExitStack) -> Path:
    """The private folder of the `--duckdb-source` snapshots, removed when the run's scopes end.

    It is engine scratch, so what a killed run leaves is counted like the engine's own."""
    from decoy_engine.fileaccess import stage_child, stage_scratch

    try:
        return stage_child(scopes.enter_context(stage_scratch(win32_stand_in=True)), "duckdb")
    except OSError as exc:
        if exc.errno not in _NO_LOCKS:
            raise
    # No directory locks here: a private folder outside the count, gone when the scopes end.
    return Path(scopes.enter_context(tempfile.TemporaryDirectory(prefix="decoy-duckdb-")))


def _stage_and_load(ctx: RunContext, admitted: AdmittedRun) -> None:
    """Everything that touches a source: `--duckdb-source` staging, the gate, the pre-scan and
    the source load. Needs an `AdmittedRun`, so the key is admitted before any of it runs."""
    # DuckDB-in sources: acquire each flagged relation read-only to a
    # temp Parquet and rewrite the in-memory source to that Parquet
    # BEFORE schema validation, so the engine only ever sees a plain
    # parquet file source (its SourceDescriptor has no duckdb variant).
    # Mirrors the engine's snapshot-to-Parquet DB-input pattern
    # (connectors.postgres_snapshot): DuckDB owns the read, masking runs
    # over the staged Parquet unchanged.
    if ctx.duckdb_source:
        _flags = list(admitted.flags)
        _raw_sources = ctx.raw.get("sources")
        if _raw_sources is None:
            _raw_sources = ctx.raw["sources"] = {}
        # The source-independent gate layers (config, compile) run on the placeholder config
        # first (r13): an invalid config keeps the gate's own error, and no database is opened.
        _probe = check_static_before_acquire(
            duckdb_probe_raw(ctx.raw, _flags),
            ctx.config,
            output_placement(ctx),
            staged=frozenset(f.table for f in _flags),
        )
        check_declared_before_acquire(_probe, _flags, ctx.config.parent)
        preflight_detectors(_probe)  # a model that cannot load refuses before any relation is read
        snapshots = _snapshot_folder(admitted.scopes)
        # The databases resolve once, in `output_placement`, so the gate and the read agree.
        for _flag, _db in zip(_flags, output_placement(ctx).inputs, strict=True):
            _tbl = _flag.table
            _parquet = acquire_relation(_db, _tbl, snapshots)
            _raw_sources[_tbl] = replaced_source(
                _raw_sources.get(_tbl), Path(_parquet), staged=True
            )

    if (
        not ctx.duckdb_source
        and isinstance(ctx.raw, dict)
        and (not ctx.chunked or ctx.raw.get("pre_scan"))
    ):
        # A post-scan or pre-scan model that cannot load refuses before the gate profiles
        # source data (the DuckDB route did it above). A chunked run has no post-scan.
        preflight_detectors(
            check_static_before_acquire(ctx.raw, ctx.config, output_placement(ctx)),
            post_scan=not ctx.chunked,
        )

    # The whole `decoy validate` gate (config, compile, preflight) before any source
    # row is read. A refusal raises into the one handler below; a pass hands back the
    # validated config, so the run validates once. The DE-02 guard above keeps a
    # mask_secret_ref value out of every schema diagnostic.
    ctx.config_dict = check_before_run(
        ctx.raw,
        ctx.config,
        GateRoute.CHUNKED if ctx.chunked else GateRoute.PLAIN,
        ctx.state,
        output_placement(ctx),
        skip_subset=ctx.no_subset,
    )
    for found in split_namespace_warnings(ctx.config_dict, ctx.config.parent):
        ctx.add_cli_warning(**found)

    # Stamp the same ref on the gate's config that `_admit` admitted, so the vault writer and the
    # engine read one ref.
    _mask_secret.apply_mask_secret(ctx.config_dict, ctx.mask_secret, error=_MaskSecretUsageError)

    ctx._ev_config_dict = ctx.config_dict
    ctx._ev_engine_version = ctx.engine_version

    # `run_pipeline` is the single non-chunked entry for mask, generate and mixed configs.
    ctx.any_generate = _has_kind(ctx.config_dict, "generate_columns")

    # Chunked mask streaming is mask-only. Reject loudly when the
    # config has any generate-kind table so the operator gets a clear
    # message instead of silently skipping those tables.
    if ctx.chunked and ctx.any_generate:
        raise _ChunkedGenerateError(
            fallback_text(
                "--chunked is only supported for mask-only configs; "
                "this config includes generate tables (generate_columns:). "
                "Run without --chunked to execute a mixed or generate pipeline."
            )
        )

    # A cheap, no-secret-access check: whether --vault was passed
    # AND at least one column declares it. Computed before
    # constructing the real vault writer (which resolves key
    # material) so the flag-conflict and native-gate usage checks
    # below run first -- a usage error should never wait on a
    # secret-reading side effect.
    vault_columns_declared = False
    if ctx.vault is not None:
        from decoy_engine.vault import iter_vault_columns

        vault_columns_declared = bool(iter_vault_columns(ctx.config_dict))
        if not vault_columns_declared:
            raise _VaultUsageError(
                fallback_text(
                    "--vault was passed but no column declares vault: true "
                    "in this config. Add `vault: true` to the columns whose "
                    "source values the vault should record."
                )
            )

    # Phase 3.1: resolve --native/--no-native intent and run the
    # shared pre-execution gate (approach 2 Stage 0/1, plus the
    # broken-companion classification of approach 3) BEFORE any
    # dispatch. `vault_active` must be known here (not just visible
    # in the config's `vault: true` columns): admission declines
    # ANY job with a live vault writer regardless of column markers,
    # so the fail-closed scoping needs the real runtime state, not a
    # config-shape proxy. Using `vault_columns_declared` here (not
    # the constructed writer) is equivalent for this decision --
    # `--vault` always fails closed above unless a vault column
    # exists, so "the flag was given and validated" already implies
    # "a writer will exist" -- without paying for key resolution
    # before the gate has had its say.
    ctx.gate_result = _native_gate.pre_execution_gate(
        intent=ctx.native_intent,
        chunked=ctx.chunked,
        any_generate=ctx.any_generate,
        config_dict=ctx.config_dict,
        vault_active=ctx.vault is not None and vault_columns_declared,
    )
    if ctx.gate_result.info_message and ctx.state.mode is not OutputMode.quiet:
        # Wrapped in Text(): a gate message is free text (e.g. a
        # remediation hint), which Rich's default string markup
        # parsing could otherwise reinterpret.
        ctx.state.err_console.print(hint("native:"), Text(ctx.gate_result.info_message))
    if ctx.gate_result.warn_message and ctx.state.mode is not OutputMode.quiet:
        ctx.state.err_console.print(warn("warning:"), Text(ctx.gate_result.warn_message))

    _require_local_io_endpoints(ctx.config_dict)
    ctx._res = _resources.resolve(max_memory=ctx.max_memory, threads=ctx.threads)
    ctx._resources_record = ctx._res.record()
    prepared = check_before_read(ctx.config_dict, ctx.config.parent, chunked=ctx.chunked)
    run_pre_scan(ctx)  # after every refusal that reads no row, before the source load
    if ctx.chunked:
        _note_chunked_key_check_skipped(ctx)
        ctx.sources = _load_chunked_sources(ctx.config_dict, ctx.config.parent, prepared)
    else:
        ctx.sources = _load_sources_from_config(
            ctx.config_dict, ctx.config.parent, lazy=True, prepared=prepared
        )
    # None is the engine default; omitting it keeps run_pipeline's call shape for
    # an unkeyed config.
    _key_kwargs = {} if ctx.key_provider is None else {"key_provider": ctx.key_provider}
    ctx.vault_writer = None
    if ctx.vault is not None:
        from decoy_engine import vault_writer_for_config

        ctx.vault_writer = vault_writer_for_config(ctx.config_dict, **_key_kwargs)
