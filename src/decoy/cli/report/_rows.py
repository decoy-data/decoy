"""What `report integrity` adds to the engine's report about rows and uncompared columns."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, NamedTuple

_NOT_COMPARED = "strategy 'passthrough': not compared with the source."
_COMPARED = "strategy 'passthrough': compared with the source by another check."


class Uncompared(NamedTuple):
    """The passthrough columns no check compared with the source."""

    passed: int  # findings that had passed and now say nothing was compared
    shown: int  # every passthrough finding that says so: the terminal line counts these


def tally(report: dict[str, Any], uncompared: Uncompared) -> None:
    """Set the four totals from the findings, once, after every check has added its own."""
    from decoy_engine.verification.postmask import severity_counts

    found = (
        finding["severity"]
        for bucket in ("residual_pii", "fk_preservation", "policy_validation")
        for finding in report.get(bucket) or ()
    )
    counts = severity_counts(found)
    report["pass_count"] = counts[0] - uncompared.passed
    report["warning_count"], report["fail_count"], report["error_count"] = counts[1:]


def note_rows(
    report: dict[str, Any],
    table: str,
    source_rows: int,
    output_rows: int,
    *,
    compared: Collection[str] = (),
    subset_declared: bool = False,
) -> Uncompared:
    """Say which passthrough columns no check compared, record a changed row count, and add the
    finding for an output that lost every row: a fail, or a warning when the pipeline declares a
    subset. The totals are `tally`'s: this only adds findings."""
    findings = list(report.get("policy_validation") or [])
    passed = shown = 0
    for finding in findings:
        if finding.get("strategy") != "passthrough":
            continue
        if finding.get("column") in compared:
            finding["message"] = _COMPARED
            continue
        shown += 1
        if finding.get("severity") == "info":
            finding["message"] = _NOT_COMPARED
            passed += 1  # nothing was passed
        else:  # a row count or a missing column: the finding stands, and nothing was compared
            finding["message"] = f"{finding.get('message')} {_NOT_COMPARED}"
    uncompared = Uncompared(passed, shown)
    if source_rows == output_rows:
        return uncompared
    report["row_counts"] = {"source": source_rows, "output": output_rows}
    if output_rows:
        return uncompared
    message = f"the output has no rows; the source has {source_rows}."
    if subset_declared:
        message += " The pipeline declares a subset, so an empty selection can be meant."
    lost = {
        "table": table,
        "column": "",
        "strategy": "",
        "severity": "warning" if subset_declared else "fail",
        "message": message,
    }
    report["policy_validation"] = [*findings, lost]
    return uncompared


def lost_rows_line(report: dict[str, Any]) -> str | None:
    """The sentence of the finding for an output with no rows, if the report has one."""
    for finding in report.get("policy_validation") or []:
        if finding.get("column") == "" and finding.get("strategy") == "":
            return str(finding["message"])
    return None
