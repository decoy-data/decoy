"""The `rows_quarantined` warning of an evidence manifest: its form, and the one reading of it.

It is an entry of the manifest's `warnings`, so the manifest schema is unchanged. It holds a
table's place in the sorted `row_counts` and a count, and no name: a reader takes the name
from the manifest's own `row_counts` entry, through the display rule of the rest of the report.
The entries are decided once, and every part of a report prints that decision.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from decoy.safe_url import DisplayCopy
from decoy.ui.card import UNLISTED_TABLE

ROWS_QUARANTINED = "rows_quarantined"


def _whole(value: object, least: int) -> int | None:
    """`value` when it is a whole number of `least` or more (`True` is not one), else None."""
    return value if type(value) is int and value >= least else None


def _warning(detail: object) -> dict[str, Any]:
    return {"code": ROWS_QUARANTINED, "provider": None, "column": None, "detail": detail}


def quarantine_warning(tables: Sequence[str], table: str, rows: int) -> dict[str, Any]:
    """The entry for `rows` set aside from `table`, one of the manifest's `tables`."""
    if _whole(rows, 1) is None:
        raise ValueError("a quarantine warning needs a whole number of rows above 0")
    return _warning({"at": sorted(tables).index(table), "rows": rows})


def _read(entry: Mapping[str, Any]) -> tuple[int | None, int | None]:
    """The place and the count an entry states; None for each that is not usable."""
    detail = entry.get("detail")
    if not isinstance(detail, Mapping):
        return None, None
    return _whole(detail.get("at"), 0), _whole(detail.get("rows"), 1)


def with_set_aside(manifest: Mapping[str, Any], shown: DisplayCopy) -> DisplayCopy:
    """`shown`, the display copy of `manifest`, with `set_aside`: a listed table's shown name to
    its count, or to None where it is unknown (entries that are unusable or disagree), and
    `unlisted`: the counts of the places `row_counts` does not list. A place is never read as
    a name. Each entry is replaced by what was decided, so no stored detail is printed."""
    counts = manifest.get("row_counts")
    names = sorted(counts) if isinstance(counts, Mapping) else []
    displayed = dict(zip(counts or {}, shown.get("row_counts") or {}, strict=False))
    entries = [
        (i, *_read(w))
        for i, w in enumerate(manifest.get("warnings") or [])
        if isinstance(w, Mapping) and w.get("code") == ROWS_QUARANTINED
    ]
    stated: dict[int, set[int | None]] = {}
    for _i, at, rows in entries:
        if at is not None:
            stated.setdefault(at, set()).add(rows)
    decided = {at: next(iter(found)) if len(found) == 1 else None for at, found in stated.items()}
    listed = {at: displayed[names[at]] for at in decided if at < len(names)}
    for i, at, _rows in entries:
        rows = None if at is None else decided[at]
        table = listed.get(at, UNLISTED_TABLE)
        detail = "unknown" if rows is None else {"table": table, "rows": rows}
        shown["warnings"][i] = _warning(detail)
    shown.set_aside = {table: decided[at] for at, table in listed.items()}
    shown.unlisted = [decided[at] for at in sorted(set(decided) - set(listed))]
    if any(at is None for _i, at, _rows in entries):  # it could speak of any other table
        shown.set_aside = dict.fromkeys(displayed.values()) | shown.set_aside
    return shown
