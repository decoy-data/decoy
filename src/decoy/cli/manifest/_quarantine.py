"""The `rows_quarantined` warning of an evidence manifest: its form, and the one check of it.

It is an entry of the manifest's `warnings`, so the manifest schema is unchanged. A table is
identified by its place in the sorted `row_counts` (`at`) together with its shown name, so two
names that display alike keep their own counts. The writer and the reader use one check.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from decoy.safe_url import DisplayCopy

ROWS_QUARANTINED = "rows_quarantined"


def _table_of(detail: object, names: Sequence[str]) -> str | None:
    """The table of a sound entry, else None: a place and a name that agree with the manifest's
    own `row_counts`, and a whole number of rows above 0 (`True` is not one)."""
    if not isinstance(detail, Mapping):
        return None
    at, rows = detail.get("at"), detail.get("rows")
    if type(at) is not int or type(rows) is not int or rows < 1 or not 0 <= at < len(names):
        return None
    return names[at] if detail.get("table") == names[at] else None


def quarantine_warning(tables: Sequence[str], table: str, rows: int) -> dict[str, Any]:
    """The entry for `rows` set aside from `table`, one of the manifest's `tables`: the table by
    place and name, and a count. No cell and no path."""
    names = sorted(tables)
    detail = {"at": names.index(table), "table": table, "rows": rows}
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


def _printed(table: str | None, detail: Mapping[str, Any] | str) -> dict[str, Any]:
    """The warning as a report prints it: the code and the checked fields, or `unknown`."""
    checked = "unknown" if table is None else {"table": table, "rows": detail["rows"]}
    return {"code": ROWS_QUARANTINED, "provider": None, "column": None, "detail": checked}


def with_set_aside(manifest: Mapping[str, Any], shown: DisplayCopy) -> DisplayCopy:
    """`shown`, the display copy of `manifest`, with `set_aside`: the displayed table name to
    its count, or to None where the count is unknown. Each entry is replaced by its checked
    form, so no stored detail is printed."""
    counts = manifest.get("row_counts")
    names = sorted(counts) if isinstance(counts, Mapping) else []
    displayed = dict(zip(counts or {}, shown.get("row_counts") or {}, strict=False))
    entries = [
        (i, w.get("detail"))
        for i, w in enumerate(manifest.get("warnings") or [])
        if isinstance(w, Mapping) and w.get("code") == ROWS_QUARANTINED
    ]
    sound: dict[str, list[Any]] = {}
    unknown: set[str] = set()
    for i, detail in entries:
        table = _table_of(detail, names)
        if table is None:
            unknown |= _named_by(detail, names)
            shown["warnings"][i] = _printed(None, detail)
        else:
            sound.setdefault(table, []).append(detail["rows"])
            shown["warnings"][i] = _printed(displayed[table], detail)
    unknown |= {table for table, found in sound.items() if len(found) > 1}
    shown.set_aside = {
        displayed[table]: None if table in unknown else found[0] for table, found in sound.items()
    } | {displayed[table]: None for table in unknown}
    return shown
