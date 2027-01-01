"""The files a run writes and the files no output may land on: one inventory for the gate and
for the early `--result` writer."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from decoy.cli.io._placement import batch_folder, delivery_root, strict_route
from decoy.cli.io._run_outputs import RunOutput, run_outputs
from decoy.cli.io._source_facts import protected_inputs

if TYPE_CHECKING:
    from decoy.cli.io._layout_errors import Label
    from decoy.cli.io._placement import OutputPlacement


def planned_outputs(
    config: Path, config_dict: dict, placement: OutputPlacement, where: Path | None
) -> tuple[tuple[RunOutput, ...], tuple[tuple[Label, Path], ...]]:
    """The files this run writes under `where`, and the files no output may be written onto.

    The one inventory for the gate and for the early `--result` writer, with the route's own
    `strict` and batch folder, so both reserve the same names."""
    fixed = placement.directory if placement.kind == "fixed" else None
    root = delivery_root(config_dict, fixed)
    written = run_outputs(
        config_dict,
        placement,
        config,
        where,
        strict=strict_route(root),
        batch=batch_folder(root),
    )
    return written, protected_inputs(config, config_dict, placement.inputs, placement.secret_ref)
