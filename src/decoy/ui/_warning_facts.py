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


def _line_lengths(detail: Mapping[str, Any]) -> str:
    """`fixed_width_line_lengths_differ`: how many lines of a table differ from its first, and
    where the first of them is. Counts and a name only, never a line."""
    rows = detail.get("rows")
    subject = "1 line" if rows == 1 else f"{rows} lines"
    verb = "differs" if rows == 1 else "differ"
    return (
        f"{subject} of table {detail.get('table')} {verb} in length from the first line, the "
        f"first at line {detail.get('first_line')}. A value may have shifted into the next column: check "
        "that line against the layout, its padding and the field boundaries."
    )


def generic_message(code_: str, table: object, column: object, detail: Mapping[str, Any]) -> str:
    from decoy_engine.reasons.warning import FIXED_WIDTH_LINE_LENGTHS_DIFFER

    if code_ == FIXED_WIDTH_LINE_LENGTHS_DIFFER:
        return _line_lengths(detail)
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
