"""The `validators:` result on the run card and in `--json`.

The engine writes `quality_metrics["validation"]["validators"]`: one result per configured check,
passes included. This module reads that block into the CLI's `validation` member and the card
lines. It holds table and column names, counts and registered codes, never a data value.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any, cast

from decoy.ui.output import ErrorContext, error_context, plain_record
from decoy.ui.records import name, word

_STATUSES = ("passed", "failed", "skipped")
_LISTED = 3


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _name(value: object, *, nullable: bool = False) -> bool:
    return isinstance(value, str) or (nullable and value is None)


def _pairs(raw: object, width: int) -> list[tuple[object, ...]] | None:
    """`raw` as a list of `width`-tuples, or None when it is not that."""
    if not isinstance(raw, (list, tuple)):
        return None
    if not all(isinstance(p, (list, tuple)) and len(p) == width for p in raw):
        return None
    return [tuple(p) for p in raw]


def _result(raw: object) -> dict[str, Any] | None:
    """One result entry, or None when any member has the wrong type. Extra fields are dropped."""
    if not isinstance(raw, dict):
        return None
    checked = _pairs(raw.get("checked"), 2)
    skipped = _pairs(raw.get("skipped"), 3)
    if checked is None or skipped is None:
        return None
    entry = raw.get("entry_index")
    if not (_name(raw.get("validator")) and _count(entry) and raw.get("status") in _STATUSES):
        return None
    if not _count(raw.get("failing_row_count")):
        return None
    if not all(_name(t) and _name(c, nullable=True) for t, c in checked):
        return None
    if not all(_name(t) and _name(c, nullable=True) and _name(code) for t, c, code in skipped):
        return None
    return {
        "validator": raw["validator"],
        "entry_index": entry,
        "status": raw["status"],
        "checked": [{"table": t, "column": c} for t, c in checked],
        "skipped": [{"table": t, "column": c, "code": code} for t, c, code in skipped],
        "failing_row_count": raw["failing_row_count"],
    }


def _warnings(raw: object) -> list[dict[str, str | None]] | None:
    """The engine's unchecked-column warnings as flat records, or None for a bad shape."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        return None
    out: list[dict[str, str | None]] = []
    for item in raw:
        detail = item.get("detail") if isinstance(item, dict) else None
        if not isinstance(detail, dict):
            return None
        code, column = item.get("code"), item.get("column")
        table, reason = detail.get("table"), detail.get("reason")
        if not (_name(code) and _name(column, nullable=True) and _name(table) and _name(reason)):
            return None
        out.append({"code": code, "table": table, "column": column, "reason": reason})
    return out


def member_record(metrics: dict[str, Any] | None) -> ErrorContext | None:
    """The `validation` member, classified once, or None.

    None when the run had no `validators:` block (no results) or when the engine block does not
    have the expected types: a malformed block is left out, never repaired or guessed at. Each
    name and schema word is classified here, where the block is read, so the ordinary document
    and a failure envelope project the same record.
    """
    section = (metrics or {}).get("validation")
    block = section.get("validators") if isinstance(section, dict) else None
    if not isinstance(block, dict) or not isinstance(block.get("passed"), bool):
        return None
    raw = block.get("results")
    if not isinstance(raw, (list, tuple)) or not raw:
        return None
    results = [_result(r) for r in raw]
    if any(r is None for r in results):
        return None
    warnings = _warnings(section.get("warnings"))
    if warnings is None:
        return None
    return error_context(
        passed=block["passed"],
        results=[
            error_context(
                validator=name(r["validator"]),
                entry_index=r["entry_index"],
                status=word(r["status"]),
                checked=[
                    error_context(table=name(c["table"]), column=name(c["column"]))
                    for c in r["checked"]
                ],
                skipped=[
                    error_context(
                        table=name(s["table"]), column=name(s["column"]), code=word(s["code"])
                    )
                    for s in r["skipped"]
                ],
                failing_row_count=r["failing_row_count"],
            )
            for r in cast("list[dict[str, Any]]", results)
        ],
        warnings=[
            error_context(
                code=word(w["code"]),
                table=name(w["table"]),
                column=name(w["column"]),
                reason=word(w["reason"]),
            )
            for w in warnings
        ],
    )


def member(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    """The `validation` member for `--json`: `member_record` as an ordinary document shows it."""
    record = member_record(metrics)
    return None if record is None else plain_record(record)


def _report_section(
    report: object, unchecked: Sequence[tuple[str, str | None, str]], code: str
) -> dict[str, Any] | None:
    if not dataclasses.is_dataclass(report) or isinstance(report, type):
        return None
    section: dict[str, Any] = {"validators": dataclasses.asdict(report)}
    if unchecked:
        section["warnings"] = [
            {"code": code, "column": c, "detail": {"table": t, "reason": r}}
            for t, c, r in unchecked
        ]
    return {"validation": section}


def member_record_from_report(
    report: object, unchecked: Sequence[tuple[str, str | None, str]] = (), code: str = ""
) -> ErrorContext | None:
    """The same record from an engine `ValidationReport`, as `ValidatorFailedError` carries it.

    `unchecked` holds the `(table, column, reason)` of each column a check named and skipped
    (the engine's `unchecked_named_columns`); `code` is the warning code each one carries.
    """
    return member_record(_report_section(report, unchecked, code))


def member_from_report(
    report: object, unchecked: Sequence[tuple[str, str | None, str]] = (), code: str = ""
) -> dict[str, Any] | None:
    """`member_record_from_report` as an ordinary document shows it."""
    record = member_record_from_report(report, unchecked, code)
    return None if record is None else plain_record(record)


def _target(entry: dict[str, Any]) -> str:
    """`validator table.column`, naming up to three targets and counting the rest."""
    names = [
        t["table"] if t["column"] is None else f"{t['table']}.{t['column']}"
        for t in (entry["checked"] or entry["skipped"])
    ]
    shown = ", ".join(names[:_LISTED])
    more = f" (+{len(names) - _LISTED} more)" if len(names) > _LISTED else ""
    return f"{entry['validator']} {shown}{more}".rstrip()


def summary(validation: dict[str, Any]) -> str:
    """The card's `Checks` value: counts by status, then the failed checks by name."""
    results = validation["results"]
    counts = [
        f"{n} {status}"
        for status in _STATUSES
        if (n := sum(1 for r in results if r["status"] == status))
    ]
    failed = [_target(r) for r in results if r["status"] == "failed"]
    return ", ".join(counts) + (": " + "; ".join(failed) if failed else "")


def detail_lines(validation: dict[str, Any]) -> list[str]:
    """One line per skipped check, with the engine's registered reason codes."""
    lines = []
    for entry in validation["results"]:
        if entry["status"] != "skipped":
            continue
        codes = ", ".join(dict.fromkeys(s["code"] for s in entry["skipped"]))
        lines.append(f"{_target(entry)} skipped: {codes}" if codes else f"{_target(entry)} skipped")
    for w in validation.get("warnings", ()):
        where = w["table"] if w["column"] is None else f"{w['table']}.{w['column']}"
        lines.append(f"{where} not checked: {w['reason']}")
    return lines
