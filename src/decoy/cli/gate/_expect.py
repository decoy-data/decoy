"""The `expect leak_check` scope warning: a named column the check will not look at.

`plan_scope` is the engine's one rule for what a `leak_check` entry covers. This asks it, on the
validated config and before any row is read, which columns the entry names in `columns:` that
the config alone rules out. `decoy run` reports the same columns after the run, with the same
code, from the engine's validation block.
"""

from __future__ import annotations

from typing import Any

from decoy.cli.gate._layers import GateFinding


def _exempt_ok(entry: dict[str, Any]) -> bool:
    """Whether `params.exempt` has the shape `plan_scope` reads: table -> [column, ...]."""
    exempt = (entry.get("params") or {}).get("exempt")
    if exempt is None:
        return True
    return isinstance(exempt, dict) and all(
        isinstance(cols, (list, tuple)) and all(isinstance(c, str) for c in cols)
        for cols in exempt.values()
    )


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
        if not _exempt_ok(entry):
            findings.append(
                GateFinding(
                    "config",
                    "error",
                    "pipeline.validation_error",
                    "leak_check params.exempt must map each table name to a list of column names.",
                    location=f"validators[{index}].params.exempt",
                    logical_path=f"validators[{index}].params.exempt",
                )
            )
            continue
        try:
            plan = plan_scope(config, entry)
        except ValueError:
            continue  # a generate-kind table: the engine refuses it on its own
        for skip in plan.config_skips():
            why = reasons.get("warning", skip.code).summary
            findings.append(
                GateFinding(
                    "config",
                    "warning",
                    str(reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED),
                    f"expect leak_check names {skip.table}.{skip.column}, "
                    f"which it will not check. {why}",
                    location=f"validators[{index}].columns",
                )
            )
    return findings
