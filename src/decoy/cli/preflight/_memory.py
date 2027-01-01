"""The memory line of `validate`: the assessment `decoy run --explain-plan` shows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from decoy.cli.preflight._capacity import _check_capacity
from decoy.cli.preflight._result import MEMORY_CHECK, _PreflightAccumulator


def _check_capacity_and_memory(
    raw: dict[str, Any], config_path: Path, acc: _PreflightAccumulator
) -> None:
    _check_capacity(raw, config_path, acc)
    _check_memory(raw, config_path.parent, acc)


def _check_memory(raw: dict[str, Any], base_dir: Path, acc: _PreflightAccumulator) -> None:
    """Warn when the job may need more memory than there is. Assessed only when every source can
    be read piece by piece, so this check reads no table whole. A job that cannot be planned here
    is not assessed: the other checks report why."""
    from decoy_engine import DecoyError, RunTuning, __version__, explain_pipeline

    from decoy.cli._sources import declared_sources, resolved_source_config
    from decoy.cli.io import lazy_sources
    from decoy.ui.progress import memory_text

    try:
        lazy = lazy_sources(raw, base_dir)
        if not lazy or set(lazy) != set(declared_sources(raw)):
            return
        plan = explain_pipeline(
            resolved_source_config(raw, base_dir),
            lazy,
            engine_version=__version__,
            base_dir=base_dir,
            tuning=RunTuning(resident_fallback=True),
            **(sink := _planned_sink(raw, lazy)),
        )
    except (DecoyError, OSError, ValueError):
        return
    memory = getattr(plan, "memory", None)
    # A provisional answer may turn out to be a job that fits: `validate` says nothing then.
    # The engine also calls it provisional when it got no sink; a run that passes none has
    # settled that, so only a pending measurement is open.
    unsure = plan.memory_notice_provisional if sink else plan.probe_required
    if memory is None or not plan.memory_notice_due or unsure:
        return
    said = memory_text(
        memory["need_bytes"],
        memory["limit_bytes"],
        container=bool(memory["limit_is_container"]),
        due=True,
    )
    acc.add_warn(name=MEMORY_CHECK, message=said)


def _planned_sink(raw: dict[str, Any], lazy: dict[str, Any]) -> dict[str, Any]:
    """The sink argument a plain `decoy run` of this job would pass, as a stand-in that opens and
    writes nothing. The run's own rule decides, asked for a run with no flags."""
    from types import SimpleNamespace

    from decoy.cli.io import TargetSink
    from decoy.cli.run._sink_policy import sink_unused_reason

    job: Any = SimpleNamespace(
        config_dict=raw,
        sources=lazy,
        vault_writer=None,
        chunked=False,
        post_validation=False,
        fidelity=False,
    )
    return {} if sink_unused_reason(job) is not None else {"sink": TargetSink.for_planning()}
