"""What a delivery knows of the rows a run set aside: how many per table, and the file's fate.

The engine reports one total (`quality_metrics["quarantine"]`), so the count per table is made
here, in one place, from the records its own removal is made from. It mirrors
`decoy_engine.quarantine._normalize_worklist` and `compute_quarantine` (trigger filter, one
count per table and row) as `execution._pipeline_finalize` and `execution._sequential` call
them. It goes when the engine exports the per-table counts.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from decoy.cli.io._layout import RunLayout

FileFate = Literal["published", "discarded", "uncertain"]
_RECEIPT_FATE: dict[str, FileFate] = {"delivered": "published", "nothing": "discarded"}


class _RowError(Protocol):
    table: str
    row_index: int
    trigger: str


def rows_set_aside(
    config: Mapping[str, Any], metrics: Mapping[str, Any], row_errors: Iterable[_RowError]
) -> dict[str, int]:
    """Rows the quarantine took from each table, each row once."""
    if not (metrics.get("quarantine") or {}).get("total_quarantined"):
        return {}
    triggers = config["quarantine"].get("triggers") or []
    rows: dict[str, set[int]] = {}
    for error in row_errors:
        if error.trigger in triggers:
            rows.setdefault(error.table, set()).add(error.row_index)
    if "validation_fail" in triggers:
        report = (metrics.get("validation") or {}).get("validators") or {}
        for finding in report.get("findings") or ():
            rows.setdefault(finding["table"], set()).update(finding["failing_row_indices"])
    return {table: len(found) for table, found in rows.items() if found}


@dataclass(frozen=True)
class QuarantinedTable:
    """One table that set rows aside, as the delivery sink knows it."""

    table: str
    rows: int
    file: FileFate
    path: Path  # where the file is published, or would have been


class QuarantineTracker:
    """The sink's notes on its quarantine file, filled as the run goes."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.rows: dict[str, int] = {}

    def placed(self, staged: str | None, layout: RunLayout, config: dict) -> str | None:
        if staged is not None:
            self.path = Path(str(layout.place_quarantine(config)))
        return staged

    def records(
        self, own_fate: FileFate | None, receipt: str | None, aborted: bool
    ) -> list[QuarantinedTable]:
        """`own_fate` is the pass-through writer's record of its own publish. Else the receipt
        decides, and with none a file is discarded only when the run was dropped and no file
        is there."""
        path = self.path
        if path is None or not self.rows:
            return []
        fate = own_fate
        if fate is None and receipt is not None:
            fate = _RECEIPT_FATE.get(receipt, "uncertain")
        if fate is None:
            fate = "discarded" if aborted and not os.path.lexists(path) else "uncertain"
        return [QuarantinedTable(table, rows, fate, path) for table, rows in self.rows.items()]
