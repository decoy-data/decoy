"""What `report integrity` adds to the engine's report about rows and uncompared columns."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

_NOT_COMPARED = "strategy 'passthrough': not compared with the source."
_COMPARED_CHILD = (
    "strategy 'passthrough' on a foreign key child: compared under the parent's strategy."
)


def note_rows(
    report: dict[str, Any],
    table: str,
    source_rows: int,
    output_rows: int,
    *,
    compared: Collection[str] = (),
    subset_declared: bool = False,
) -> None:
    """Say which passthrough columns no check compared, record a changed row count, and judge an
    output that lost every row: a fail, or a warning when the pipeline declares a subset."""
    findings = list(report.get("policy_validation") or [])
    for finding in findings:
        if finding.get("strategy") != "passthrough":
            continue
        if finding.get("column") in compared:
            finding["message"] = _COMPARED_CHILD
        elif finding.get("severity") == "info":
            finding["message"] = _NOT_COMPARED
            report["pass_count"] = int(report.get("pass_count") or 0) - 1  # nothing was passed
        else:  # a row count or a missing column: the finding stands, and nothing was compared
            finding["message"] = f"{finding.get('message')} {_NOT_COMPARED}"
    if source_rows == output_rows:
        return
    report["row_counts"] = {"source": source_rows, "output": output_rows}
    if output_rows:
        return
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
    count = "warning_count" if subset_declared else "fail_count"
    report[count] = int(report.get(count) or 0) + 1


def not_compared_columns(report: dict[str, Any]) -> int:
    findings = report.get("policy_validation") or []
    return sum(str(finding.get("message")).endswith(_NOT_COMPARED) for finding in findings)


def lost_rows_line(report: dict[str, Any]) -> str | None:
    """The sentence of the finding for an output with no rows, if the report has one."""
    for finding in report.get("policy_validation") or []:
        if finding.get("column") == "" and finding.get("strategy") == "":
            return str(finding["message"])
    return None
