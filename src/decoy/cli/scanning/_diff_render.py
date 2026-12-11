"""The tables under the `decoy scan diff` card (moved out of `scan.py`, which only wires options)."""

from __future__ import annotations

from rich.console import RenderableType

from decoy.cli.scanning._diff import ScanDiff
from decoy.ui.output import OutputState
from decoy.ui.table import make_table
from decoy.ui.theme import hint, risk_high, risk_med


def _risk(bucket: str, text: str, plain: bool = True) -> RenderableType:
    """`text` coloured by its PII bucket; a low bucket is plain text or, with `plain=False`, a hint."""
    if bucket == "high":
        return risk_high(text)
    if bucket == "med":
        return risk_med(text)
    return text if plain else hint(text)


def _score(value: object) -> str:
    return f"{value:.2f}" if isinstance(value, (int, float)) else "-"


def _bucket_changes(state: OutputState, rows: list, title: str, *, colour_new: bool) -> None:
    if not rows:
        return
    t = make_table("Field", "Old", "New", title=title)
    for r in rows:
        new_text = f"{r['new_bucket']} ({r['new_score']:.2f})"
        t.add_row(
            r["name"],
            f"{r['old_bucket']} ({r['old_score']:.2f})",
            _risk(r["new_bucket"], new_text) if colour_new else new_text,
        )
    state.console.print(t)


def _fields_added(state: OutputState, rows: list) -> None:
    if not rows:
        return
    t = make_table("Field", "PII score", "Bucket", title="Fields added")
    for r in rows:
        t.add_row(r["name"], _score(r["pii_score"]), _risk(r["pii_bucket"], r["pii_bucket"], False))
    state.console.print(t)


def _fields_removed(state: OutputState, rows: list) -> None:
    if not rows:
        return
    t = make_table("Field", "PII score (was)", "Bucket (was)", title="Fields removed")
    for r in rows:
        t.add_row(r["name"], _score(r["pii_score"]), r["pii_bucket"])
    state.console.print(t)


def _groups(state: OutputState, groups: list, title: str) -> None:
    if not groups:
        return
    t = make_table("Group", title=title)
    for g in groups:
        t.add_row("(" + " + ".join(g) + ")")
    state.console.print(t)


def render_diff_tables(state: OutputState, diff: ScanDiff) -> None:
    _bucket_changes(state, diff.pii_increased, "PII bucket increased", colour_new=True)
    _bucket_changes(state, diff.pii_decreased, "PII bucket decreased", colour_new=False)
    _fields_added(state, diff.added_rows)
    _fields_removed(state, diff.removed_rows)
    _groups(state, diff.qi_added, "Quasi-identifier groups added")
    _groups(state, diff.qi_removed, "Quasi-identifier groups removed")
