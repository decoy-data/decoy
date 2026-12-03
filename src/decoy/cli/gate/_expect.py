"""The `expect leak_check` scope warning: a named column the check will not look at.

`plan_scope` is the engine's one rule for what a `leak_check` entry covers. This asks it, on the
validated config and before any row is read, which columns the entry names in `columns:` that
the config alone rules out. `decoy run` reports the same columns after the run, with the same
code, from the engine's validation block.
"""

from __future__ import annotations

from typing import Any

from decoy.cli.gate._layers import GateFinding


def _why(code: str) -> str:
    """Why a registered skip code leaves a named column unchecked, in words for the reader."""
    from decoy_engine import reasons

    words = {
        str(reasons.warning.LEAK_CHECK_SKIP_PASSTHROUGH): (
            "the column is kept (passthrough), so nothing changed to compare"
        ),
        str(reasons.warning.LEAK_CHECK_SKIP_EXEMPT): "the column is listed under exempt",
        str(reasons.warning.LEAK_CHECK_SKIP_FK_CHILD): (
            "the column is a foreign key child, so it follows its parent"
        ),
        str(reasons.warning.LEAK_CHECK_SKIP_WHEN): "the column has a `when` condition",
    }
    return words.get(code, code)


def expect_scope_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One warning for each column a `leak_check` entry names and will not check."""
    from decoy_engine import reasons
    from decoy_engine.validators import plan_scope

    findings: list[GateFinding] = []
    for index, entry in enumerate(config.get("validators") or []):
        if not isinstance(entry, dict) or entry.get("name") != "leak_check":
            continue
        if not entry.get("columns"):
            continue  # the default scope names nothing, so a skip there is no surprise
        try:
            plan = plan_scope(config, entry)
        except ValueError:
            continue  # a generate-kind table: the engine refuses it on its own
        for skip in plan.config_skips():
            why = _why(skip.code)
            findings.append(
                GateFinding(
                    "config",
                    "warning",
                    str(reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED),
                    f"expect leak_check names {skip.table}.{skip.column}, "
                    f"which it will not check: {why}.",
                    location=f"validators[{index}].columns",
                )
            )
    return findings
