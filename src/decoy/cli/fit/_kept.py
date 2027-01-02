"""The lines and fields of the fit summary about what the snapshot keeps of the source."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rich.markup import escape

from decoy.cli.gate import consent_columns
from decoy.cli.gen import position_labels, shown_names
from decoy.ui.output import OutputState
from decoy.ui.theme import hint


@dataclass(frozen=True)
class KeptValues:
    """What a plain snapshot keeps of the source, asked once and shown the same way everywhere.

    `kept` is the engine's list of columns that keep real values (labels, numbers, observed
    sentinel dates, cells of a joint). `consent` is the part of it that generating needs
    `allow_real_categories: true` for, as the engine's own column check says. Names are the
    snapshot's, for lookup; `shown()` gives them through the display rule."""

    kept: list[str] = field(default_factory=list)
    consent: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, list[str]]:
        """The names as the snapshot has them, the keys of `columns`: a program matches them."""
        return {"real_values_kept": self.kept, "allow_real_categories_needed": self.consent}


def kept_values(snapshot: dict[str, Any], *, dp: bool) -> KeptValues:
    """The disclosure of a plain snapshot. A DP release is judged by the run, not listed here."""
    if dp:
        return KeptValues()
    from decoy_engine.generation.statistical import snapshot_kept_value_columns

    kept = list(snapshot_kept_value_columns(snapshot))
    needing = consent_columns(snapshot, kept)
    return KeptValues(kept, needing)


def print_joints_and_kept_values(
    state: OutputState, snapshot: dict[str, Any], kept: KeptValues
) -> None:
    """The joint columns, and the columns that keep real values. Dates and cells of a joint are
    listed without advice: only labels and exact numbers need `allow_real_categories: true`."""
    if snapshot["joints"]:
        pairs = ", ".join("x".join(shown_names(j["columns"])) for j in snapshot["joints"])
        state.console.print(f"  joints captured: {escape(pairs)}")
    order = list(snapshot["columns"])
    if kept.kept:
        listed = escape(", ".join(position_labels(kept.kept, order)))
        state.console.print(f"  real values kept for: {listed}.")
    if kept.consent:
        names = escape(", ".join(position_labels(kept.consent, order)))
        state.console.print(
            f"  To generate from {names}, add `allow_real_categories: true` to the column in the "
            "config."
        )


def columns_line(snapshot: dict[str, Any], null_rates: dict[str, float]) -> str:
    """`name (kind, 3.0% null), ...` with each name through the display rule before it is joined."""
    names = list(snapshot["columns"])
    parts = []
    for name, shown in zip(names, shown_names(names), strict=True):
        share = f", {null_rates[name]:.1%} null" if null_rates.get(name) else ""
        parts.append(f"{escape(shown)} ({snapshot['columns'][name]['kind']}{share})")
    return ", ".join(parts)


def print_withheld(state: OutputState, snapshot: dict[str, Any], withheld: list[str]) -> None:
    """What a plain fit withheld: the names through the display rule, printed as plain text."""
    if not withheld or snapshot.get("value_policy") == "raw":
        return
    names = ", ".join(shown_names(withheld))
    state.console.print(
        f"  {len(withheld)} sensitive column(s) withheld: {names} (no cell values kept; numbers "
        "reduced to one range, dates to years)",
        markup=False,
    )
    state.console.print(
        " ",
        hint("hint:"),
        "to sample these as categories, re-run with --include-values (the file then holds real "
        "data). A DP release (--epsilon) needs a certified DP install; see decoy explain "
        "differential-privacy.",
    )
