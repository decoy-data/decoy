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
    from decoy_engine.safe_output import SafeText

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
            **_planned_sink(raw, lazy),
        )
    except (DecoyError, OSError, ValueError):
        return
    memory = getattr(plan, "memory", None)
    # A provisional answer may turn out to be a job that fits: `validate` says nothing then.
    if memory is None or not plan.memory_notice_due or plan.memory_notice_provisional:
        return
    said = memory_text(
        memory["need_bytes"],
        memory["limit_bytes"],
        container=bool(memory["limit_is_container"]),
        due=True,
    )
    if plan.probe_required:
        said = SafeText.literal_template(
            "{said} A run measures memory first.", texts={"said": said}
        )
    acc.add_warn(name=MEMORY_CHECK, message=said)
