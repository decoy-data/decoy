"""Cells a run emptied: counted from the engine's figures, and shown only for what went out.

One entry for each column and reason. Every surface (terminal, `--json`, the run result and
evidence) takes its records from `emptied_warnings`, so they cannot disagree.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from decoy._safe_messages import name_text, render
from decoy.cli.io import deliverable
from decoy.cli.run._context import delivery_withheld, sample_discarded
from decoy.cli.run._warning_codes import CELLS_EMPTIED, SENTINEL_CELLS_EMPTIED, warning_entry
from decoy.ui.summary import render_warnings
from decoy.ui.theme import hint

if TYPE_CHECKING:
    from decoy.cli.run._context import RunContext
    from decoy.ui.output import OutputState


def emptied_cells(metrics: Mapping[str, Any]) -> list[dict]:
    """The engine's declared-casting counts as entries: a code, the config's own names and a
    number. No value is read or kept.

    The engine leaves a column it will not name out of the map and keeps it in the total, so
    the rest of the total is one entry with no name."""
    from decoy_engine import reasons

    # The engine files its counts under the name of this reason code.
    counts = metrics.get(str(reasons.route.DECLARED_CASTING)) or {}
    entries: list[dict] = []
    for table, found in (counts.get("by_table") or {}).items():
        for column, cell in found["by_column"].items():
            for code, number in (
                (CELLS_EMPTIED, cell.get("parse_null", 0) + cell.get("output_null", 0)),
                (SENTINEL_CELLS_EMPTIED, cell.get("sentinel_to_null", 0)),
            ):
                if number:
                    entries.append(
                        {"code": code, "table": table, "column": column, "count": number}
                    )
    rest = counts.get("total_substitutions", 0) - sum(e["count"] for e in entries)
    if rest > 0:
        entries.append({"code": CELLS_EMPTIED, "table": None, "column": None, "count": rest})
    return entries


def _reportable(ctx: RunContext) -> list[dict]:
    """The entries this run may report, for the tables it set out to write.

    A withheld delivery and a discarded sample report none, and a failed run has dropped its
    counts (`RunContext.run_failed`), so a count never speaks of output that did not go out. A table with no
    target is not written, so it is not counted; the entry with no name is kept only when every
    table is written."""
    entries = getattr(ctx, "_emptied", None)
    if not entries or delivery_withheld(ctx) or sample_discarded(ctx):
        return []
    written = deliverable(ctx.config_dict)
    whole = all(table["name"] in written for table in ctx.config_dict["tables"])
    return [e for e in entries if (whole if e["table"] is None else e["table"] in written)]


def emptied_warnings(ctx: RunContext) -> list[dict]:
    """The reportable entries as warnings of the run, with names as a person may see them."""
    found = []
    for entry in _reportable(ctx):
        table, column = (
            None if entry[part] is None else render(name_text(entry[part]))
            for part in ("table", "column")
        )
        shown = {**entry, "table": table, "column": column}
        found.append(
            warning_entry(
                entry["code"],
                _sentence(shown),
                table=table,
                column=column,
                detail={"cells": entry["count"]},
            )
        )
    return found


def _sentence(entry: Mapping[str, Any]) -> str:
    count = entry["count"]
    cells = "1 cell was" if count == 1 else f"{count} cells were"
    if entry["column"] is None:  # the totals do not say why, so neither does the line
        return f"{cells} emptied in columns whose names are not shown"
    at = f"table {entry['table']}, column {entry['column']}: {cells} emptied"
    if entry["code"] == SENTINEL_CELLS_EMPTIED:
        return f"{at} by sentinel_to_null"
    return f"{at} because the value did not fit the declared type (error_policy null)"


def warned(records: list[dict]) -> list[dict]:
    """The records that are warnings: all but the notes."""
    return [r for r in records if r["code"] != SENTINEL_CELLS_EMPTIED]


def print_warnings_and_notes(state: OutputState, records: list[dict]) -> None:
    """The terminal's warning list, then one `Note:` line for each note."""
    render_warnings(state, warned(records))
    for record in records:
        if record["code"] == SENTINEL_CELLS_EMPTIED:
            state.console.print(hint("  Note:"), record["message"], markup=False, highlight=False)
