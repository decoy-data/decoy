"""What `report integrity` adds to the engine's report about rows and uncompared columns."""

from __future__ import annotations

from typing import Any

_NOT_COMPARED = "strategy 'passthrough': not compared with the source."


def note_rows(report: dict[str, Any], table: str, source_rows: int, output_rows: int) -> None:
    """Call a passthrough column not compared, record a changed row count, and fail an output
    that lost every row."""
    findings = list(report.get("policy_validation") or [])
    for finding in findings:
        if finding.get("strategy") == "passthrough" and finding.get("severity") == "info":
            finding["message"] = _NOT_COMPARED
            report["pass_count"] = int(report.get("pass_count") or 0) - 1  # nothing was passed
    if source_rows == output_rows:
        return
    report["row_counts"] = {"source": source_rows, "output": output_rows}
    if output_rows:
        return
    lost = {
        "table": table,
        "column": "",
        "strategy": "",
        "severity": "fail",
        "message": f"the output has no rows; the source has {source_rows}.",
    }
    report["policy_validation"] = [*findings, lost]
    report["fail_count"] = int(report.get("fail_count") or 0) + 1


def not_compared_columns(report: dict[str, Any]) -> int:
    findings = report.get("policy_validation") or []
    return sum(finding.get("message") == _NOT_COMPARED for finding in findings)
