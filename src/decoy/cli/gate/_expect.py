"""The `expect leak_check` scope warning: a named column the check will not look at.

`plan_scope` is the engine's one rule for what a `leak_check` entry covers. This asks it, on the
validated config and before any row is read, which columns the entry names in `columns:` that
the config alone rules out. `decoy run` reports the same columns after the run, with the same
code, from the engine's validation block.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from decoy._display import Loc
from decoy._safe_slots import name_slot
from decoy._text_codes import PIPELINE_VALIDATION_ERROR
from decoy.cli.gate._layers import GateFinding

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def _exempt_ok(entry: dict[str, Any]) -> bool:
    """Whether `params.exempt` has the shape `plan_scope` reads: table -> [column, ...]."""
    exempt = (entry.get("params") or {}).get("exempt")
    if exempt is None:
        return True
    return isinstance(exempt, dict) and all(
        isinstance(cols, (list, tuple)) and all(isinstance(c, str) for c in cols)
        for cols in exempt.values()
    )


def _skip_text(table: str, column: str | None, why: SafeText | None) -> SafeText:
    """`expect leak_check names <table>.<column>, which it will not check. <reason summary>`."""
    from decoy_engine.safe_output import SafeText

    head = SafeText.literal_template(
        "expect leak_check names {table}.{column}, which it will not check.",
        names={"table": name_slot(table), "column": name_slot(column or "")},
    )
    if why is None:
        return cast("SafeText", head)
    return cast(
        "SafeText", SafeText.literal_template("{head} {why}", texts={"head": head, "why": why})
    )


def expect_scope_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One warning for each column a `leak_check` entry names and will not check."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText, safe_reason_summary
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
                    PIPELINE_VALIDATION_ERROR,
                    cast(
                        "SafeText",
                        SafeText.const(
                            "leak_check params.exempt must map each table name to a list of "
                            "column names."
                        ),
                    ),
                    location=Loc.of("validators", index, "params", "exempt"),
                )
            )
            continue
        try:
            plan = plan_scope(config, entry)
        except ValueError:
            continue  # a generate-kind table: the engine refuses it on its own
        for skip in plan.config_skips():
            why = safe_reason_summary("warning", skip.code)
            findings.append(
                GateFinding(
                    "config",
                    "warning",
                    str(reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED),
                    _skip_text(skip.table, skip.column, why),
                    location=Loc.of("validators", index, "columns"),
                )
            )
    return findings
