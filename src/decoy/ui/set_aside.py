"""The rows a run set aside, as the evidence manifest records and shows them.

They are entries of the manifest's `warnings`, so the manifest schema is unchanged. A manifest
with no such entry reads as before.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ROWS_QUARANTINED = "rows_quarantined"


def quarantine_record(table: str, rows: int) -> dict[str, Any]:
    """The warning entry for `rows` set aside from `table`: a name and a count, no cell."""
    detail = {"table": table, "rows": rows}
    return {"code": ROWS_QUARANTINED, "provider": None, "column": None, "detail": detail}


def _set_aside_counts(manifest: Mapping[str, Any]) -> dict[str, Any]:
    return {
        entry["detail"]["table"]: entry["detail"].get("rows")
        for entry in manifest.get("warnings") or []
        if isinstance(entry, Mapping)
        and entry.get("code") == ROWS_QUARANTINED
        and isinstance(entry.get("detail"), Mapping)
        and isinstance(entry["detail"].get("table"), str)
    }


def row_count_table(manifest: Mapping[str, Any]) -> tuple[list[str], list[list[Any]]]:
    """The columns and rows of a report's row count table. The `Set aside` column is there
    only when a run set rows aside."""
    counts = manifest.get("row_counts") or {}
    aside = _set_aside_counts(manifest)
    if not aside:
        return ["Table", "Rows"], [[table, rows] for table, rows in counts.items()]
    rows = [[table, rows, aside.get(table, 0)] for table, rows in counts.items()]
    return ["Table", "Rows", "Set aside"], rows
