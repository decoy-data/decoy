"""The strategy entries of an evidence manifest, and the words a report shows for one.

An entry names the configured rule and whether it has a condition (`when`). It is no count of
changed cells, and the condition's text is never recorded: it can hold a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CONFIGURED_RULES = "The list names the configured rules, not a count of changed cells."


def strategy_entries(config: dict[str, Any]) -> list[dict[str, Any]]:
    """One entry for each column the config writes or generates, in config order."""
    entries: list[dict[str, Any]] = []
    for table in config.get("tables") or []:
        if not isinstance(table, dict):
            continue
        name = table.get("name", "")
        entries.extend(
            _entry(name, column, column.get("strategy", ""))
            for column in table.get("columns") or []
            if isinstance(column, dict)
        )
        entries.extend(
            _entry(name, column, "generate")
            for column in table.get("generate_columns") or []
            if isinstance(column, dict)
        )
    return entries


def _entry(table: str, column: Mapping[str, Any], strategy: str) -> dict[str, Any]:
    return {
        "table": table,
        "column": column.get("name", ""),
        "strategy": strategy,
        "conditional": bool(column.get("when")),
    }


def strategy_words(entry: Mapping[str, Any]) -> str:
    """One entry in words. A record that does not say is "not recorded", never "no condition"."""
    strategy = str(entry.get("strategy") or "")
    if not strategy:
        return "no rule"
    if strategy == "passthrough":
        return strategy
    conditional = entry.get("conditional")
    if conditional is True:
        return f"{strategy}, only in rows that meet its condition"
    if conditional is False:
        return strategy
    return f"{strategy} (condition not recorded)"
