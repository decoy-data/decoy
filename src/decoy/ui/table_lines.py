"""The per-table lines under the run card."""

from __future__ import annotations

from typing import Any

from decoy.ui.output import OutputState


def render_table_lines(state: OutputState, table_records: list[dict[str, Any]]) -> None:
    """Table, rows and file; then the rows set aside, when there are any."""
    if not table_records:
        return
    state.console.print()
    for rec in table_records:
        rows = rec.get("rows")
        count = "rows n/a" if rows is None else f"{rows} rows"
        where = "no file" if rec.get("path") is None else str(rec["path"])
        lines = [f"  {rec.get('name', '?')}  {count}  {where}"]
        aside = rec.get("quarantined_rows")
        if aside:
            noun = "row" if aside == 1 else "rows"
            kept = rec.get("quarantine_file") or "the quarantine file was not kept"
            lines.append(f"    {aside} {noun} set aside: {kept}")
        # Names and paths come from the config: print them as plain text, never folded.
        for line in lines:
            state.console.print(line, markup=False, highlight=False, soft_wrap=True)
