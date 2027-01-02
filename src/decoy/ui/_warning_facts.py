"""The one line a warning with no wording of its own prints: its code, where, and its facts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _fact(value: object) -> str:
    """A detail value for the human line. A dict or list prints its size, not its contents,
    because some warnings carry per-row maps; `--json` keeps the full detail."""
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        return f"<{len(value)} entries>"
    return str(value)


def generic_message(code_: str, table: object, column: object, detail: Mapping[str, Any]) -> str:
    where = ", ".join(
        f"{label} {value}" for label, value in (("table", table), ("column", column)) if value
    )
    head = f"{code_} ({where})" if where else code_
    # `spans.<detector>` (text_mask) is what `by_detector` says, so the line shows it once.
    skip = ("table", "column")
    facts = ", ".join(
        f"{k}={_fact(v)}" for k, v in detail.items() if k not in skip and not k.startswith("spans.")
    )
    return f"{head}: {facts}" if facts else head


def share_text(rate: float) -> str:
    """A share of cells as a percentage for people: a share above 0 never shows as `0%`, and
    one below 1 never shows as `100%`."""
    if rate <= 0:
        return "0%"
    if rate >= 1:
        return "100%"
    percent = rate * 100
    if percent < 1:
        return "less than 1%"
    return "more than 99%" if percent >= 99.5 else f"{round(percent)}%"
