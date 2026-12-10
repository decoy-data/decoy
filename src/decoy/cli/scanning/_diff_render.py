"""The tables under the `decoy scan diff` card (moved out of `scan.py`, which only wires options)."""

from __future__ import annotations

from decoy.cli.scanning._diff import ScanDiff
from decoy.ui.output import OutputState
from decoy.ui.table import make_table
from decoy.ui.theme import hint, risk_high, risk_med


def render_diff_tables(state: OutputState, diff: ScanDiff) -> None:
    if diff.pii_increased:
        t = make_table("Field", "Old", "New", title="PII bucket increased")
        for r in diff.pii_increased:
            new_cell_text = f"{r['new_bucket']} ({r['new_score']:.2f})"
            if r["new_bucket"] == "high":
                new_cell = risk_high(new_cell_text)
            elif r["new_bucket"] == "med":
                new_cell = risk_med(new_cell_text)
            else:
                new_cell = new_cell_text
            t.add_row(
                r["name"],
                f"{r['old_bucket']} ({r['old_score']:.2f})",
                new_cell,
            )
        state.console.print(t)

    if diff.pii_decreased:
        t = make_table("Field", "Old", "New", title="PII bucket decreased")
        for r in diff.pii_decreased:
            t.add_row(
                r["name"],
                f"{r['old_bucket']} ({r['old_score']:.2f})",
                f"{r['new_bucket']} ({r['new_score']:.2f})",
            )
        state.console.print(t)

    if diff.added_rows:
        t = make_table("Field", "PII score", "Bucket", title="Fields added")
        for r in diff.added_rows:
            score = r["pii_score"]
            score_cell = f"{score:.2f}" if isinstance(score, (int, float)) else "-"
            bucket = r["pii_bucket"]
            if bucket == "high":
                bucket_cell = risk_high(bucket)
            elif bucket == "med":
                bucket_cell = risk_med(bucket)
            else:
                bucket_cell = hint(bucket)
            t.add_row(r["name"], score_cell, bucket_cell)
        state.console.print(t)

    if diff.removed_rows:
        t = make_table("Field", "PII score (was)", "Bucket (was)", title="Fields removed")
        for r in diff.removed_rows:
            score = r["pii_score"]
            score_cell = f"{score:.2f}" if isinstance(score, (int, float)) else "-"
            t.add_row(r["name"], score_cell, r["pii_bucket"])
        state.console.print(t)

    if diff.qi_added:
        t = make_table("Group", title="Quasi-identifier groups added")
        for g in diff.qi_added:
            t.add_row("(" + " + ".join(g) + ")")
        state.console.print(t)

    if diff.qi_removed:
        t = make_table("Group", title="Quasi-identifier groups removed")
        for g in diff.qi_removed:
            t.add_row("(" + " + ".join(g) + ")")
        state.console.print(t)
