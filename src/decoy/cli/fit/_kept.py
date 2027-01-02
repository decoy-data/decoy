"""The lines and fields of the fit summary about what the snapshot keeps of the source."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rich.markup import escape

from decoy.cli.gate import consent_codes
from decoy.cli.gen import shown_names


@dataclass(frozen=True)
class KeptValues:
    """What a plain snapshot keeps of the source, asked once and shown the same way everywhere.

    `kept` is the engine's list of columns that keep real values (labels, numbers, observed
    sentinel dates, cells of a joint). `consent` is the part of it that generating needs
    `allow_real_categories: true` for, as the engine's own column check says. Names are the
    snapshot's, for lookup; `shown()` gives them through the display rule."""

    kept: list[str] = field(default_factory=list)
    consent: list[str] = field(default_factory=list)

    def shown(self) -> dict[str, list[str]]:
        return {
            "real_values_kept": shown_names(self.kept),
            "allow_real_categories_needed": shown_names(self.consent),
        }


def kept_values(snapshot: dict[str, Any], *, dp: bool) -> KeptValues:
    """The disclosure of a plain snapshot. A DP release is judged by the run, not listed here."""
    if dp:
        return KeptValues()
    from decoy_engine.generation.statistical import (
        StatisticalSpecError,
        load_spec,
        snapshot_kept_value_columns,
    )

    kept = list(snapshot_kept_value_columns(snapshot))
    needing: list[str] = []
    for name in kept:
        try:
            load_spec({"name": name, "type": "statistical"}, snapshot=snapshot)
        except StatisticalSpecError as refusal:
            if str(refusal.code) in consent_codes():
                needing.append(name)
    return KeptValues(kept, needing)


def print_joints_and_kept_values(state: Any, snapshot: dict[str, Any], kept: KeptValues) -> None:
    """The joint columns, and the columns that keep real values. Dates and cells of a joint are
    listed without advice: only labels and exact numbers need `allow_real_categories: true`."""
    if snapshot["joints"]:
        pairs = ", ".join("x".join(shown_names(j["columns"])) for j in snapshot["joints"])
        state.console.print(f"  joints captured: {escape(pairs)}")
    shown = kept.shown()
    if shown["real_values_kept"]:
        state.console.print(
            f"  real values kept for: {escape(', '.join(shown['real_values_kept']))}."
        )
    if shown["allow_real_categories_needed"]:
        names = escape(", ".join(shown["allow_real_categories_needed"]))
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
