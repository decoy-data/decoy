"""The lines of the fit summary about what the snapshot keeps of the source."""

from __future__ import annotations

from typing import Any

from rich.markup import escape


def print_joints_and_kept_values(state: Any, snapshot: dict[str, Any], *, dp: bool) -> None:
    """The joint columns, and the columns that keep real values. The second list is the engine's
    (`snapshot_kept_value_columns`), so the summary and the run agree on which columns need
    `allow_real_categories: true`. A DP release is judged by the run, not listed here."""
    if snapshot["joints"]:
        pairs = ", ".join("x".join(j["columns"]) for j in snapshot["joints"])
        state.console.print(f"  joints captured: {escape(pairs)}")
    if dp:
        return
    from decoy_engine.generation.statistical import snapshot_kept_value_columns

    if kept := snapshot_kept_value_columns(snapshot):
        state.console.print(
            f"  real values kept for: {escape(', '.join(kept))}. To generate from such a column, "
            "add `allow_real_categories: true` to it in the config."
        )
