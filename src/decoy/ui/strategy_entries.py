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
        "conditional": is_conditional(column),
    }


def is_conditional(column: Mapping[str, Any]) -> bool:
    """Whether the column's rule has a `when`, by the engine's own predicate."""
    # Imported here so the engine stays off the CLI's start-up path.
    from decoy_engine.plan.column_access import has_when

    return has_when(column)


def conditional_fault(strategies: list[Any]) -> int | None:
    """The position of the first entry of a read manifest whose `conditional` is not true or
    false. A missing key says "not recorded" and is no fault."""
    for position, entry in enumerate(strategies):
        if isinstance(entry, Mapping) and "conditional" in entry:
            if not isinstance(entry["conditional"], bool):
                return position
    return None


def strategy_words(entry: Mapping[str, Any]) -> str:
    """One entry in words, about the rule and never about rows. A record that does not say is
    "not recorded", never "no condition"."""
    strategy = str(entry.get("strategy") or "")
    if not strategy:
        return "no rule"
    conditional = entry.get("conditional")
    if conditional is True:
        return f"{strategy} (has a condition)"
    if conditional is False:
        return strategy
    return f"{strategy} (condition not recorded)"


def finding_words(finding: Mapping[str, Any]) -> str:
    """The strategy cell of a residual finding. Only a finding that says whether its rule has a
    condition is worded; the engine's own findings keep the name."""
    if "conditional" in finding:
        return strategy_words(
            {"strategy": finding.get("configured_strategy"), "conditional": finding["conditional"]}
        )
    return str(finding.get("configured_strategy") or "-")
