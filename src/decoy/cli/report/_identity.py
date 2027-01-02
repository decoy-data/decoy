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

from decoy.cli.gate import composite_columns, fk_parents, registered_strategies
from decoy.ui.strategy_entries import is_conditional, strategy_words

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


# The label of a composite column whose own `strategy` text is not a registered name.
_COMPOSITE = "composite"


def _surviving(
    source: Sequence[object], masked: Sequence[object], written: str | None
) -> tuple[int, int]:
    """(cells compared, source texts still present), for files whose rows do not line up."""
    originals = {a for a in source if _held(a, written)}
    held = [b for b in masked if isinstance(b, str) and b]
    return len(held), sum(b != written and b in originals for b in held)


def _ancestor_strategy(
    config: Mapping[str, Any], at: tuple[str, str], known: frozenset[str]
) -> str | None:
    """The first masking strategy above an FK child, through every declared parent and chain.
    None when every ancestor keeps its value."""
    columns = {
        (t.get("name"), c.get("name")): c
        for t in config.get("tables") or []
        for c in t.get("columns") or []
    }
    parents = fk_parents(config)
    pending, seen = list(parents.get(at, [])), {at}
    while pending:
        node = pending.pop(0)
        if node in seen:
            continue
        seen.add(node)
        above = parents.get(node)
        if above:
            pending.extend(above)
            continue
        strategy = columns.get(node, {}).get("strategy")
        if strategy in known and strategy != "passthrough":
            return strategy
    return None


def _effective_columns(
    config: Mapping[str, Any], table: str
) -> list[tuple[str, str, Mapping[str, Any], bool]]:
    """(column name, strategy label, column entry, certain) for each masked column of `table`.

    Only a registered name or a fixed label comes out. `certain` is an unconditional `redact`
    that the column itself declares."""
    columns = next(
        (t.get("columns") or [] for t in config.get("tables") or [] if t.get("name") == table), []
    )
    known = registered_strategies()
    composite = composite_columns(columns)
    parents = fk_parents(config)
    out: list[tuple[str, str, Mapping[str, Any], bool]] = []
    for column in columns:
        name, strategy = column["name"], column.get("strategy")
        if (table, name) in parents:
            inherited = _ancestor_strategy(config, (table, name), known)
            if inherited is not None:
                out.append((name, inherited, {}, False))
        elif name in composite:
            label = strategy if strategy in known else _COMPOSITE
            if label != "passthrough":
                out.append((name, label, column, False))
        elif strategy in known and strategy != "passthrough":
            certain = strategy == "redact" and not column.get("when")
            out.append((name, strategy, column, certain))
    return out


def _said(strategy: str, entry: Mapping[str, Any]) -> str:
    """The strategy in words; a child key has no entry of its own, so its name is all there is."""
    if not entry:
        return strategy
    return strategy_words({"strategy": strategy, "conditional": is_conditional(entry)})


def source_identity_findings(
    source: Mapping[str, Sequence[object]],
    masked: Mapping[str, Sequence[object]],
    table: str,
    config: Mapping[str, Any],
    reported: Sequence[Mapping[str, Any]],
    compared_columns: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Report entries (the engine's residual finding shape) for `table`.

    `source` and `masked` map each column of the two files to its cells, read as text. Only a
    registered strategy name reaches a finding. When the rows do not line up, which the policy
    check reports, only an unconditional `redact` column is checked, by value. Each column
    whose cells were really compared is added to `compared_columns`."""
    from decoy_engine.verification.postmask import ResidualPIIFinding

    findings: list[dict[str, Any]] = []
    for name, strategy, entry, certain in _effective_columns(config, table):
        if name not in source or name not in masked:
            continue
        written = _written_text(entry)
        if len(source[name]) == len(masked[name]):
            compared, same = _counts(source[name], masked[name], written)
        elif certain:
            compared, same = _surviving(source[name], masked[name], written)
        else:
            continue
        if compared and compared_columns is not None:
            compared_columns.add(name)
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
                f"strategy {_said(strategy, entry)!r}."
            ),
            source_identity_rate=same / compared,
            source_compared=True,
        )
        # A column with its own entry says whether its rule has a condition.
        own = {"conditional": is_conditional(entry)} if entry else {}
        findings.append(asdict(finding) | own)
    return findings
