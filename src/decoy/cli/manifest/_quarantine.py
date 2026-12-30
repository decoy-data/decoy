"""The `rows_quarantined` warning of an evidence manifest: its form, and the one check of it.

It is an entry of the manifest's `warnings`, so the manifest schema is unchanged. A table is
identified by its place in the sorted `row_counts` (`at`) together with its shown name, so two
names that display alike keep their own counts. The writer and the reader use one check.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from decoy._display import WITHHELD
from decoy._safe_slots import name_refused
from decoy.safe_url import DisplayCopy

ROWS_QUARANTINED = "rows_quarantined"


def _shown_table(name: str) -> str:
    return WITHHELD if name_refused(name) else name


def _table_of(detail: object, names: Sequence[str]) -> str | None:
    """The table of a sound entry, else None: a place and a name that agree, a whole number of
    rows above 0 (`True` is not one) and a path that is text."""
    if not isinstance(detail, Mapping):
        return None
    at, rows = detail.get("at"), detail.get("rows")
    if type(at) is not int or type(rows) is not int or rows < 1 or not 0 <= at < len(names):
        return None
    if detail.get("table") != _shown_table(names[at]):
        return None
    return names[at] if isinstance(detail.get("path", ""), str) else None


def quarantine_warning(
    tables: Sequence[str], table: str, rows: int, path: str | None
) -> dict[str, Any]:
    """The entry for `rows` set aside from `table`, one of the manifest's `tables`: names, a
    count and, when the file is known to be there, its path. No cell."""
    names = sorted(tables)
    detail: dict[str, Any] = {"at": names.index(table), "table": _shown_table(table), "rows": rows}
    if path is not None:
        detail["path"] = path
    if _table_of(detail, names) != table:
        raise ValueError("a quarantine warning needs a whole number of rows above 0")
    return {"code": ROWS_QUARANTINED, "provider": None, "column": None, "detail": detail}


def _named_by(detail: object, names: Sequence[str]) -> set[str]:
    """The tables an unsound entry can be read to speak of; all of them when it names none."""
    found = set()
    if isinstance(detail, Mapping):
        at = detail.get("at")
        if type(at) is int and 0 <= at < len(names):
            found.add(names[at])
        found.update(name for name in names if name == detail.get("table"))
    return found or set(names)


def with_set_aside(manifest: Mapping[str, Any], shown: DisplayCopy) -> DisplayCopy:
    """`shown`, the display copy of `manifest`, with `set_aside`: the displayed table name to
    the displayed detail of its entry, or to None where the count is unknown."""
    counts = manifest.get("row_counts")
    names = sorted(counts) if isinstance(counts, Mapping) else []
    entries = [
        (i, w.get("detail"))
        for i, w in enumerate(manifest.get("warnings") or [])
        if isinstance(w, Mapping) and w.get("code") == ROWS_QUARANTINED
    ]
    sound: dict[str, list[int]] = {}
    unknown: set[str] = set()
    for i, detail in entries:
        table = _table_of(detail, names)
        if table is None:
            unknown |= _named_by(detail, names)
        else:
            sound.setdefault(table, []).append(i)
    unknown |= {table for table, found in sound.items() if len(found) > 1}
    displayed = dict(zip(counts or {}, shown.get("row_counts") or {}, strict=False))
    shown.set_aside = {
        displayed[table]: None if table in unknown else shown["warnings"][found[0]]["detail"]
        for table, found in sound.items()
    } | {displayed[table]: None for table in unknown}
    return shown
