"""The out-of-core-FK capacity check of `decoy validate preflight` (OOM checker v1)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

from decoy._safe_messages import SafeMessageError
from decoy.cli.gate import GateFinding, GateResult, capacity_codes, source_line
from decoy.cli.gate._place import config_place
from decoy.cli.preflight import _text
from decoy.cli.preflight._result import (
    CAPACITY_CHECK,
    DECLARED_COLUMNS_CHECK,
    MEMORY_CHECK,
    PLAN_UNCOMPILABLE_CHECK,
    SOURCE_UNREADABLE_CHECK,
    _PreflightAccumulator,
)

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def _local_sources(raw: dict[str, Any], base_dir: Path) -> Iterator[tuple[object, Path | None]]:
    """Each declared FILE-type source: its key and its path (None when it names none), as the
    reader resolves it, so a check looks at the file that is opened."""
    from decoy.cli._sources import resolved_source_config

    sources = raw.get("sources")
    if not isinstance(sources, dict):
        return
    typed = {k: v for k, v in sources.items() if isinstance(v, dict)}
    typed = {k: {**v, "type": v.get("type") or "file"} for k, v in typed.items()}
    for key, src in resolved_source_config({"sources": typed}, base_dir)["sources"].items():
        if src["type"] == "file":
            text = src.get("path")
            yield key, Path(str(text)) if text else None


def _file_sources_missing_on_disk(raw: dict[str, Any], base_dir: Path) -> bool:
    """True if any declared FILE-type source does not resolve to a readable
    regular file, resolved the SAME way `estimate_job_capacity`,
    `_check_source_files`, and `decoy run` resolve them (relative to
    `base_dir`, the pipeline YAML's directory -- R2). All three now agree on
    resolution, so a source missing where the runner would look is reported
    by Step 4 as a `fail` AND skipped here, never silently passed.

    Root-cause guard: a source already reported missing by Step 4 would still reach
    `estimate_job_capacity`, which raises on an unreadable source and would crash the whole
    command before `_emit_preflight_result` prints any finding. Skipping a check whose
    precondition is already known false is not swallowing a defect; it matches the
    non-file-source skip below.
    """
    for _key, path in _local_sources(raw, base_dir):
        if path is None or not path.is_file():
            return True
        # Present but UN-OPENABLE counts too: a
        # permission-denied file opens-then-fails, and `estimate_job_capacity`
        # -> `profile_source` opens the source, so with the broad catch removed
        # (R3) it would crash the command. Skip the estimate; Step 4's
        # readability check already reported the `fail`. This tests filesystem
        # ACCESSIBILITY only (open + zero-byte read) -- a file that opens but is
        # truncated/corrupt/wrong-format is NOT caught here (parsing would be
        # required); that case is handled downstream by the estimator's typed
        # `capacity_source_unprofilable` error, rendered as a capacity fail.
        try:
            with path.open("rb") as fh:
                fh.read(0)
        except OSError:
            return True
    return False


def _refused_source(raw: dict[str, Any]) -> str | None:
    """The declared source key a `source_file.*` refusal without a table name belongs to, or None.

    The refusal comes from reading a local file, and the engine's text is never read here. With
    exactly one local file source the key is that source's; with several the refusal names none,
    since the code alone cannot tell them apart."""
    sources = raw.get("sources")
    if not isinstance(sources, dict):
        return None
    local = [
        k
        for k, v in sources.items()
        if isinstance(k, str) and isinstance(v, dict) and v.get("type") in ("file", None)
    ]
    return local[0] if len(local) == 1 else None


def _check_capacity(raw: dict[str, Any], config_path: Path, acc: _PreflightAccumulator) -> None:
    """Predict the out-of-core-FK memory-capacity gate before a run starts.

    R4 honest framing: this covers the out-of-core-FK route's memory check,
    which has two branches -- an ADVISORY build-floor prediction (an over-cap
    floor WARNS with a recommended size, it does not refuse) and a hard fan-in
    impossibility guard (the only branch that exits EXIT_CAPACITY). `decoy run`
    fully loads every source into memory BEFORE it ever calls the engine, so an
    ingestion `MemoryError` or OS OOM-kill happens before this gate runs; a
    "capacity: OK" here says nothing about that. See the module docstring's
    "OOM checker v1" note.

    R3: `estimate_job_capacity` returns a typed verdict
    (`UNKNOWN` for expected indeterminacy) or raises. A plan the engine
    rejects (`PlanCompileError`) becomes a `capacity.plan_uncompilable` FAIL;
    any other exception is a real defect and propagates, since folding it
    into a WARN would report a false pass. Only the TWO guarded
    early-returns below (non-file sources, a source already known
    missing/unreadable from disk) skip the estimator. The second
    exists because a missing source is also one of the estimator's documented
    propagating cases: without it, a source Step 4 (`_check_source_files`)
    already flagged would crash the command before any finding is printed.

    Scope + posture: this section reads FILE-source metadata (parquet footer /
    a bounded local sample) to size the job. To keep preflight local and
    no-network, it runs only when every source is a file; if any source is
    non-file (database/API), capacity is "not checked" here rather than opening
    a remote connection during a "local" preflight.
    """
    import decoy_engine.execution as _engine_execution

    # Preserve preflight's local, no-network posture: the engine estimate reads
    # each source, which for a non-file source means opening a DB/remote
    # connection. A "local" preflight must not do that, so skip capacity when
    # any source is non-file (matches _check_source_files' file-only scope).
    sources = raw.get("sources") or {}
    if isinstance(sources, dict) and any(
        isinstance(s, dict) and (s.get("type") or "file") != "file" for s in sources.values()
    ):
        acc.add_pass(
            name=CAPACITY_CHECK,
            message=_text.capacity_skipped_remote(),
        )
        return

    # A source already known missing/unreadable (Step 4 already reported this
    # as a `fail`) cannot be estimated -- see `_file_sources_missing_on_disk`'s
    # docstring for why this guard exists (a real regression it fixes).
    if _file_sources_missing_on_disk(raw, config_path.parent):
        acc.add_pass(
            name=CAPACITY_CHECK,
            message=_text.capacity_skipped_missing(),
        )
        return

    from decoy_engine import (
        CapacityVerdict,
        ExecutionError,
        FixedWidthParseError,
        PipelineValidationError,
        PlanCompileError,
        parse_pipeline_config,
    )

    from decoy._safe_messages import failure_text

    # Narrow catches only (R3): the estimator is the first read that parses a source, so a
    # corrupt file (`capacity_source_unprofilable`) or a column the config and file disagree on
    # (`source_file.*`) surfaces here as a FAIL, not a traceback. Any other exception is an
    # estimator defect and propagates, never degraded into a WARN or a false pass.
    config_dump = parse_pipeline_config(raw).model_dump()
    try:
        estimate = _engine_execution.estimate_job_capacity(config_dump, base_dir=config_path.parent)
    except ExecutionError as exc:
        if exc.code in capacity_codes():
            # The build-floor gate is advisory, so the estimator no longer returns
            # INSUFFICIENT for it, but a capacity refusal found while resolving the
            # memory budget still propagates as this ExecutionError. The set is the
            # engine's own, so `decoy run` agrees on every code. Render it like the
            # INSUFFICIENT verdict below: a FAIL that trips EXIT_CAPACITY.
            acc.capacity_insufficient = True
            detail = failure_text(exc)
            acc.add_fail(
                name=CAPACITY_CHECK,
                message=_text.insufficient(detail),
                code=exc.code,
                detail=detail,
            )
            return
        if exc.code != "capacity_source_unprofilable":
            raise
        acc.add_fail(
            name=SOURCE_UNREADABLE_CHECK,
            message=_text.capacity_source_unparsed(exc.__cause__, exc),
            code=exc.code,
        )
        return
    except (PipelineValidationError, FixedWidthParseError) as exc:
        # The engine's one declared-column check, and a file its reader cannot take apart, with
        # the code `decoy run` gives.
        line = source_line(exc, raw, config_path.parent, _refused_source(raw))
        if line is None:
            raise
        acc.add_fail(
            name=DECLARED_COLUMNS_CHECK,
            message=line,
            location=config_place(getattr(exc, "path", None), raw).location,
            code=exc.code,
        )
        return
    except PlanCompileError as exc:
        # Own check name so CHUNKED's CAPACITY_CHECK downgrade cannot make it a warning.
        # Only the structured code and path are shown, never the engine's message text.
        from decoy_engine import NamespaceConfigError

        acc.add_fail(
            name=PLAN_UNCOMPILABLE_CHECK,
            message=_text.capacity_plan_uncompilable(
                exc.code, isinstance(exc, NamespaceConfigError)
            ),
            location=config_place(exc.path, raw).location,
            code=exc.code,
        )
        return

    if estimate.verdict is CapacityVerdict.FIT and estimate.warned:
        # FIT no longer means "clears the build-floor budget" -- it
        # means "no hard impossibility detected". `warned=True` marks an
        # adverse build-floor prediction (relation-build only; excludes
        # resident inputs, accumulated outputs, and ingestion peak); render
        # it as a WARNING, not a green PASS, so `--fail-on-warning` can act
        # on it, but the job is not refused either way.
        acc.add_warn(name=CAPACITY_CHECK, message=_text.capacity_advisory(estimate))
    elif estimate.verdict is CapacityVerdict.FIT:
        acc.add_pass(
            name=CAPACITY_CHECK,
            message=_text.capacity_ok(estimate.needed_bytes, estimate.available_bytes),
        )
    elif estimate.verdict is CapacityVerdict.INSUFFICIENT:
        acc.capacity_insufficient = True
        detail = _text.insufficient_detail(estimate)
        acc.add_fail(
            name=CAPACITY_CHECK,
            message=_text.insufficient(detail),
            code=estimate.code,
            detail=detail,
        )
    elif estimate.verdict is CapacityVerdict.UNKNOWN:
        # An uncertain route (a byte-estimate-promoted OOC job) forces UNKNOWN,
        # but a build-floor advisory can still ride along on the estimate. Surface
        # it as a warning so the recommendation is not lost and --fail-on-warning
        # can act on it, exactly as it does on the confirmed FIT+warned path.
        if estimate.warned:
            acc.add_warn(name=CAPACITY_CHECK, message=_text.capacity_advisory_unconfirmed(estimate))
        else:
            acc.add_pass(name=CAPACITY_CHECK, message=_text.capacity_not_checked())
    else:  # NOT_APPLICABLE
        acc.add_pass(name=CAPACITY_CHECK, message=_text.capacity_not_applicable())


def with_memory_finding(result: GateResult, config_path: Path) -> GateResult:
    """`decoy validate`'s report with the memory line. `decoy run` goes through the same gate and
    says its own line when it runs, so the gate itself does not hold this."""
    if result.config is not None:
        acc = _PreflightAccumulator()
        _check_memory(result.config, config_path.parent, acc)
        result.findings.extend(
            GateFinding("preflight", "warning", check.name, check.message) for check in acc.checks
        )
    return result


def _check_memory(raw: dict[str, Any], base_dir: Path, acc: _PreflightAccumulator) -> None:
    """Warn when the job may need more memory than there is. It makes no pass over a source and
    writes no row: a job whose assessment would need either is not assessed, and neither is one
    that cannot be planned here (the other checks report why)."""
    from decoy_engine import DecoyError, explain_pipeline

    from decoy.cli._sources import declared_sources, resolved_source_config
    from decoy.cli.io import lazy_sources
    from decoy.ui.progress import memory_text

    try:
        # A pipe can be read once, and an idle one never returns: the other checks report it.
        if _needs_the_data(raw) or _file_sources_missing_on_disk(raw, base_dir):
            return
        lazy = lazy_sources(raw, base_dir)
        if not lazy or set(lazy) != set(declared_sources(raw)):
            return
        options = _planning_options(raw, lazy)
        plan = explain_pipeline(
            resolved_source_config(raw, base_dir), lazy, base_dir=base_dir, **options
        )
    except (DecoyError, SafeMessageError, OSError, ValueError):
        return
    memory = getattr(plan, "memory", None)
    # A provisional answer may turn out to be a job that fits: `validate` says nothing then.
    # The engine also calls it provisional when it got no sink; a run that passes none has
    # settled that, so only a pending measurement is open.
    unsure = plan.memory_notice_provisional if "sink" in options else plan.probe_required
    if memory is None or not plan.memory_notice_due or unsure:
        return
    said = memory_text(
        memory["need_bytes"],
        memory["limit_bytes"],
        container=bool(memory["limit_is_container"]),
        due=True,
    )
    acc.add_warn(name=MEMORY_CHECK, message=cast("SafeText", said))


def _needs_the_data(config: dict[str, Any]) -> bool:
    """Whether planning the run reads through a source or stages rows: a source that is not
    Parquet (only a Parquet footer gives the row facts without a pass), a subset, a table
    transform, a declared column the run holds, or a source that a generate table declares."""
    from decoy_engine.config import generate_columns_of
    from decoy_engine.declared_casting import declared_needs_resident

    tables = config.get("tables") or []
    sources = config.get("sources") or {}
    return bool(
        any(source.get("format") != "parquet" for source in sources.values())
        or config.get("subset")
        or any(table.get("transforms") for table in tables)
        or declared_needs_resident(config)
        or any(generate_columns_of(t) and t.get("name") in sources for t in tables)
    )


def _planning_options(config: dict[str, Any], lazy: dict[str, Any]) -> dict[str, Any]:
    """The options a plain `decoy run` of this job would plan with, from the run's own function:
    its memory budget and threads, its sink decision, its route switches. The one difference is
    that a plan here never reads a table whole."""
    from decoy_engine import __version__

    from decoy import _native_gate, _resources
    from decoy.cli.run._execute import pipeline_kwargs
    from decoy.cli.run._sink_policy import planning_sink

    job: Any = SimpleNamespace(
        config_dict=config,
        sources=lazy,
        engine_version=__version__,
        resolver=None,
        key_provider=None,
        vault_writer=None,
        sample=None,
        no_subset=False,
        fidelity=False,
        post_validation=False,
        check_output_enforce=False,
        chunked=False,
        chunk_size=None,
        _res=_resources.resolve(),
        gate_result=_native_gate.pre_execution_gate(
            intent="default", chunked=False, any_generate=False, config_dict=config
        ),
    )
    options = pipeline_kwargs(job)
    options["tuning"] = dataclasses.replace(options["tuning"], resident_fallback=False)
    if (sink := planning_sink(job)) is not None:
        options["sink"] = sink
    return options
