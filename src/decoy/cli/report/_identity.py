"""Masked cells that still equal their source cell, for every column with a masking strategy.

The engine's residual check starts from its detectors, which need about half of a column to
match before they look at it, so a partly unmasked column passes. This compares the two files
as text, cell by cell, whatever the detectors found. `redact` writes one known text, so a
surviving source cell under it cannot be intended and is a fail. Under any other strategy, with
a `when` condition, or on an FK child, an unchanged cell can be, so it is a warning.

A cell the CSV reader takes as missing (empty, `NA`, `NULL` and the like) is not compared,
which is how `decoy run` reads it too. `passthrough` columns (a
column a group keeps is one) are not compared. A finding holds names and counts, no cell.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any, Literal

from decoy.cli.gate import fk_parents, group_heads_by_member, registered_strategies

DETECTOR_ID = "source_identity"
# What `redact` writes when the column sets no `redact_with`.
_DEFAULT_REDACTION = "REDACTED"


def _written_text(column: Mapping[str, Any]) -> str | None:
    """The one text `redact` puts in every cell, or None when it writes no text or the column
    has another strategy. A source cell that already holds it is equal without being a leak."""
    if column.get("strategy") != "redact":
        return None
    settings = column.get("provider_config")
    if not isinstance(settings, Mapping):
        return _DEFAULT_REDACTION
    value = settings.get("redact_with", _DEFAULT_REDACTION)
    return None if value is None else str(value)


def _held(cell: object, written: str | None) -> bool:
    """Whether a cell holds something to leak. Empty and missing cells do not."""
    return isinstance(cell, str) and cell not in ("", written)


def _counts(
    source: Sequence[object], masked: Sequence[object], written: str | None
) -> tuple[int, int]:
    """(cells compared, cells equal), row against row."""
    pairs = [(a, b) for a, b in zip(source, masked, strict=True) if _held(a, written)]
    return len(pairs), sum(a == b for a, b in pairs)


def _surviving(
    source: Sequence[object], masked: Sequence[object], written: str | None
) -> tuple[int, int]:
    """(cells compared, source texts still present), for files whose rows do not line up."""
    originals = {a for a in source if _held(a, written)}
    held = [b for b in masked if _held(b, written)]
    return len(held), sum(b in originals for b in held)


def _effective_columns(
    config: Mapping[str, Any], table: str
) -> list[tuple[str, Mapping[str, Any], bool]]:
    """(column name, the column entry that decides its masking, inherited) for `table`.

    An FK child takes its parent column's entry and a member of a coherent group whose own
    strategy is not registered takes the group head's."""
    tables = {t.get("name"): t.get("columns") or [] for t in config.get("tables") or []}
    columns = tables.get(table, [])
    known = registered_strategies()
    heads = group_heads_by_member(columns)
    parents = fk_parents(config)
    out: list[tuple[str, Mapping[str, Any], bool]] = []
    for column in columns:
        name = column["name"]
        parent = parents.get((table, name))
        if parent is not None:
            entry = next((c for c in tables.get(parent[0], []) if c.get("name") == parent[1]), None)
            if entry is not None:
                out.append((name, entry, True))
            continue
        deciding = column if column.get("strategy") in known else heads.get(name, column)
        out.append((name, deciding, False))
    return out


def source_identity_findings(
    source: Mapping[str, Sequence[object]],
    masked: Mapping[str, Sequence[object]],
    table: str,
    config: Mapping[str, Any],
    reported: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Report entries (the engine's residual finding shape) for `table`.

    `source` and `masked` map each column of the two files to its cells, read as text. Only a
    registered strategy name reaches a finding. When the rows do not line up, which the policy
    check reports, only an unconditional `redact` column is checked, by value."""
    from decoy_engine.verification.postmask import ResidualPIIFinding

    known = registered_strategies()
    findings: list[dict[str, Any]] = []
    for name, entry, inherited in _effective_columns(config, table):
        strategy = entry.get("strategy")
        if strategy not in known or strategy == "passthrough":
            continue
        if name not in source or name not in masked:
            continue
        certain = strategy == "redact" and not entry.get("when") and not inherited
        written = _written_text(entry)
        if len(source[name]) == len(masked[name]):
            compared, same = _counts(source[name], masked[name], written)
        elif certain:
            compared, same = _surviving(source[name], masked[name], written)
        else:
            continue
        if not same:
            continue
        severity: Literal["fail", "warning"] = "fail" if certain else "warning"
        if any(
            f.get("table") == table
            and f.get("column") == name
            and f.get("severity") in ("fail", "error")
            for f in reported
        ):
            continue  # the engine already fails this column
        finding = ResidualPIIFinding(
            table=table,
            column=name,
            detector_id=DETECTOR_ID,
            match_rate=same / compared,
            severity=severity,
            configured_strategy=strategy,
            sample_match_count=same,
            message=(
                f"{same} of {compared} non-empty output cells equal a source cell under "
                f"strategy {strategy!r}."
            ),
            source_identity_rate=same / compared,
            source_compared=True,
        )
        findings.append(asdict(finding))
    return findings
