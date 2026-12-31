"""Run-summary card -- the Panel printed after a meaningful command finishes.

See CLI_UX_GUIDE.md section 8. Card renders only in default (TTY) mode --
suppressed by --json (structured output covers it) and --quiet.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from decoy.ui.output import OutputMode, OutputState
from decoy.ui.theme import code, error, hint, success, warn

_STATUS_GLYPHS = {
    "ok": ("v", "success"),
    "warn": ("!", "warn"),
    "error": ("x", "error"),
}


def render_card(
    state: OutputState,
    *,
    command: str,
    facts: list[tuple[str, str]],
    next_hint: str | None = None,
    status: str = "ok",
) -> None:
    """Print a run-summary Panel to stdout.

    `facts` is a list of (label, value) pairs rendered as a two-column body.
    `next_hint` becomes the `Next:` line at the bottom. `status` is "ok" /
    "warn" / "error" -- decides the leading glyph.
    """
    if state.mode in (OutputMode.json, OutputMode.quiet):
        return

    glyph, glyph_token = _STATUS_GLYPHS.get(status, _STATUS_GLYPHS["ok"])
    if glyph_token == "success":
        title_glyph: Text = success(glyph)
    elif glyph_token == "warn":
        title_glyph = warn(glyph)
    else:
        title_glyph = error(glyph)

    title = Text.assemble(title_glyph, " ", (command, "accent"))

    body = Table.grid(padding=(0, 2))
    body.add_column(style="info", no_wrap=True)
    body.add_column(style="info")
    for label, value in facts:
        body.add_row(label, code(value))

    state.console.print(Panel(body, title=title, title_align="left", border_style="accent"))
    if next_hint:
        print_next(state.console, next_hint)


def print_next(console: Console, text: str) -> None:
    """The `Next:` line, on one line outside any box: a copied command has to run."""
    console.print(hint("Next:"), code(text), soft_wrap=True)


# A place an evidence manifest names and its `row_counts` does not list.
UNLISTED_TABLE = "a table that is not listed"


def set_aside_sentence(table: str, rows: int) -> str:
    """The one sentence for the rows a quarantine took. `table` is `table NAME`, or
    `UNLISTED_TABLE`. It says nothing of where the rows are."""
    noun, verb = ("row", "was") if rows == 1 else ("rows", "were")
    were = "is" if rows == 1 else "are"
    return f"{rows} {noun} of {table} {verb} set aside and {were} not in the output."


def render_table_lines(state: OutputState, table_records: list[dict[str, Any]]) -> None:
    """The per-table lines under the run card: table, rows and file; then the rows set aside."""
    if not table_records:
        return
    state.console.print()
    for rec in table_records:
        rows = rec.get("rows")
        count = "rows n/a" if rows is None else f"{rows} rows"
        where = "no file" if rec.get("path") is None else str(rec["path"])
        lines = [f"  {rec.get('name', '?')}  {count}  {where}"]
        if aside := rec.get("quarantined_rows"):
            name = f"table {rec.get('name', '?')}"
            lines.append(f"    {set_aside_sentence(name, aside)}")
        # Names and paths come from the config: print them as plain text, never folded.
        for line in lines:
            state.console.print(line, markup=False, highlight=False, soft_wrap=True)
