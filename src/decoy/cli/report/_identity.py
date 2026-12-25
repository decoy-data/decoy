"""Masked cells that still equal their source cell, for every column with a masking strategy.

The engine's residual check starts from its detectors, which need about half of a column to
match before they look at it, so a partly unmasked column passes. This compares the two files
as text, cell by cell, whatever the detectors found. Under `redact` and `hash` a surviving
source cell cannot be legitimate, so it is a fail. Under any other strategy, or with a `when`
condition, an unchanged cell can be intended, so it is a warning. `passthrough` columns (a
column a group keeps is one) are not compared. A finding holds names and counts, no cell.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

DETECTOR_ID = "source_identity"
_DESTROYS_WHOLE_CELL = frozenset({"redact", "hash"})
# What `redact` writes when the column sets no `redact_with`.
_DEFAULT_REDACTION = "REDACTED"


def _written_text(column: Mapping[str, Any]) -> str | None:
    """The one text `redact` puts in every cell, or None for another strategy. A source cell
    that already holds it is equal to the output without being a leak."""
    if column.get("strategy") != "redact":
        return None
    settings = column.get("provider_config")
    value = settings.get("redact_with") if isinstance(settings, Mapping) else None
    return _DEFAULT_REDACTION if value is None else str(value)


def _counts(source: Sequence[Any], masked: Sequence[Any], written: str | None) -> tuple[int, int]:
    """(cells compared, cells equal). Empty and missing source cells hold nothing to leak."""
    compared = same = 0
    for before, after in zip(source, masked, strict=True):
        if not isinstance(before, str) or before in ("", written):
            continue
        compared += 1
        same += before == after
    return compared, same


def _already_reported(found: Sequence[Mapping[str, Any]], severity: str) -> bool:
    """True when the engine's finding on this column already says at least as much."""
    return any(
        f.get("severity") in ("fail", "error")
        or (severity == "warning" and (f.get("source_identity_rate") or 0) > 0)
        for f in found
    )


def source_identity_findings(
    source: Any,
    masked: Any,
    table: str,
    config: Mapping[str, Any],
    reported: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Report entries (the engine's residual finding shape) for `table`.

    `source` and `masked` are the two files read as text. Frames of different lengths do not
    line up by row, which the policy check reports, so nothing is compared then."""
    from decoy_engine.verification.postmask import ResidualPIIFinding

    if len(source) != len(masked):
        return []
    columns = next(
        (t.get("columns") or [] for t in config.get("tables") or [] if t.get("name") == table), []
    )
    findings: list[dict[str, Any]] = []
    for column in columns:
        name, strategy = column.get("name"), column.get("strategy")
        if strategy == "passthrough" or name not in source.columns or name not in masked.columns:
            continue
        compared, same = _counts(list(source[name]), list(masked[name]), _written_text(column))
        if not same:
            continue
        certain = strategy in _DESTROYS_WHOLE_CELL and not column.get("when")
        severity = "fail" if certain else "warning"
        here = [f for f in reported if f.get("table") == table and f.get("column") == name]
        if _already_reported(here, severity):
            continue
        finding = ResidualPIIFinding(
            table=table,
            column=name,
            detector_id=DETECTOR_ID,
            match_rate=same / compared,
            severity=severity,
            configured_strategy=strategy,
            sample_match_count=same,
            message=(
                f"{same} of {compared} non-empty output cells equal their source cell under "
                f"strategy {strategy!r}."
            ),
            source_identity_rate=same / compared,
            source_compared=True,
        )
        findings.append(asdict(finding))
    return findings
