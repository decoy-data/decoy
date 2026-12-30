"""The `rows_quarantined` warning of an evidence manifest: its form, and the check of it.

It is an entry of the manifest's `warnings`, so the manifest schema is unchanged. A table is
named by its place in the sorted `row_counts` (`at`), so two names that display alike keep
their own counts. An entry that does not hold up, or one of two for a table, gives no count.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy.safe_url import DisplayCopy

ROWS_QUARANTINED = "rows_quarantined"
FILE_STATES = ("published", "discarded", "uncertain")


def quarantine_warning(
    at: int, table: str, rows: int, file: str, path: str | None
) -> dict[str, Any]:
    """The entry for `rows` set aside: names, a count and what became of the file, no cell."""
    if rows <= 0 or file not in FILE_STATES:
        raise ValueError("a quarantine warning needs rows and a file state")
    detail = {"at": at, "table": table, "rows": rows, "file": file}
    if path is not None:
        detail["path"] = path
    return {"code": ROWS_QUARANTINED, "provider": None, "column": None, "detail": detail}


def _whole(value: object, low: int) -> bool:
    return type(value) is int and value >= low


def _sound(detail: object, tables: int) -> bool:
    return (
        isinstance(detail, Mapping)
        and _whole(detail.get("at"), 0)
        and detail["at"] < tables
        and _whole(detail.get("rows"), 1)
        and detail.get("file", "published") in FILE_STATES
        and isinstance(detail.get("path", ""), str)
    )


def with_set_aside(manifest: Mapping[str, Any], shown: DisplayCopy) -> DisplayCopy:
    """`shown`, the display copy of `manifest`, with `set_aside`: the displayed table name of
    each sound entry to its displayed detail. An unsound entry is left as a warning with no
    detail."""
    warnings = manifest.get("warnings") or []
    counts = manifest.get("row_counts")
    counts = counts if isinstance(counts, Mapping) else {}
    mine = {
        i: w.get("detail")
        for i, w in enumerate(warnings)
        if isinstance(w, Mapping) and w.get("code") == ROWS_QUARANTINED
    }
    sound = {i: d for i, d in mine.items() if _sound(d, len(counts))}
    places = [d["at"] for d in sound.values()]
    names = sorted(counts)
    displayed = dict(zip(counts, shown.get("row_counts") or {}, strict=False))
    shown.set_aside = {}
    for i in mine:
        if i in sound and places.count(sound[i]["at"]) == 1:
            shown.set_aside[displayed[names[sound[i]["at"]]]] = shown["warnings"][i]["detail"]
        else:
            shown["warnings"][i]["detail"] = {}
    return shown
