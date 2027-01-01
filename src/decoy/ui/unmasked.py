"""The block `decoy run` and `decoy validate` print for unmasked sensitive columns.

Text from table names, column names, detector ids and strategy names only. The verdict holds no
value from the data, and nothing here reads a source.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import yaml
from rich.console import Console
from rich.text import Text

from decoy.ui.theme import warn


class PreScanKindView(Protocol):
    """The fields of the engine's `PreScanKind` this package reads."""

    detector_id: str
    source: str
    model_id: str | None
    model_version: str | None


class PreScanFindingView(Protocol):
    """The fields of the engine's `PreScanFinding` this package reads."""

    table: str
    column: str
    sources: tuple[str, ...]
    partial: bool
    kinds: tuple[PreScanKindView, ...]
    strategy: str | None
    confirm_strategy: str | None


class PreScanVerdictView(Protocol):
    """The fields of the engine's `PreScanVerdict` this package reads."""

    status: str
    findings: tuple[PreScanFindingView, ...]
    detectors: tuple[str, ...]
    tables_scanned: tuple[str, ...]
    blocking: bool


# What each detector looks for, in words. A detector without a name shows its id.
KIND_NAMES: dict[str, str] = {
    "address": "address",
    "biometric_id": "biometric identifier",
    "cvv": "card security code",
    "device_id": "device number",
    "email": "email address",
    "eu_date": "date",
    "fax_number": "fax number",
    "first_name": "first name",
    "health_plan_id": "health plan number",
    "iban": "IBAN",
    "icd10": "diagnosis code",
    "ipv4": "IP address",
    "iso_date": "date",
    "last_name": "last name",
    "license_num": "licence number",
    "location": "place name",
    "mrn": "medical record number",
    "npi": "provider number (NPI)",
    "pan": "card number",
    "person_name": "person name",
    "ssn": "SSN",
    "street_address": "street address",
    "url": "web address",
    "us_date": "date",
    "us_phone": "phone number",
    "us_zip": "ZIP code",
    "vehicle_id": "vehicle number",
}
MAX_ROWS = 10
NOT_RUN_LINE = "the check before the run could not read the source."
RUN_HOW = (
    "  To keep a column as it is, confirm it: `decoy validate CONFIG` prints the entry. "
    "To mask it, give it a rule."
)


def _shown(name: str) -> str:
    """A name as one terminal line: control characters are escaped."""
    return name if name.isprintable() else name.encode("unicode_escape").decode("ascii")


def _kinds(finding: PreScanFindingView) -> str:
    words = (KIND_NAMES.get(k.detector_id, k.detector_id) for k in finding.kinds)
    return ", ".join(dict.fromkeys(words))


def _state(finding: PreScanFindingView) -> str:
    return "masked only in some rows" if finding.partial else "stays unmasked"


def _rows(columns: Sequence[PreScanFindingView]) -> list[str]:
    names = [f"{_shown(f.table)}.{_shown(f.column)}" for f in columns]
    kinds = [_kinds(f) for f in columns]
    wide, wider = max(map(len, names)), max(map(len, kinds))
    return [
        f"  {name:<{wide}}  {kind:<{wider}}  {_state(f)}"
        for name, kind, f in zip(names, kinds, columns, strict=True)
    ]


def _yaml_item(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each entry as one item of a YAML list."""
    return [
        "- "
        + yaml.safe_dump(
            dict(entry), default_flow_style=True, sort_keys=False, width=1 << 30
        ).strip()
        for entry in entries
    ]


@dataclass(frozen=True)
class EntryForm:
    """How a pipeline file holds the entries that confirm a column."""

    where: str  # the place in the file, in words
    lines: Callable[[Sequence[Mapping[str, Any]]], list[str]]  # the entries of one column


YAML_ENTRIES = EntryForm("under post_scan, dismissed", _yaml_item)


def _entries(finding: PreScanFindingView) -> list[dict[str, Any]]:
    """The `post_scan.dismissed` entries that confirm one column: one for each kind."""
    entries = []
    for kind in finding.kinds:
        entry = {
            "table": finding.table,
            "column": finding.column,
            "detector_id": kind.detector_id,
            "source": kind.source,
            "strategy": finding.confirm_strategy,
        }
        if kind.model_id is not None:
            entry |= {"model_id": kind.model_id, "model_version": kind.model_version}
        entries.append(entry)
    return entries


def _how_with_entries(columns: Sequence[PreScanFindingView], form: EntryForm) -> list[str]:
    lines = [
        f"  To keep a column as it is, add its entry to the pipeline file {form.where}. "
        "To mask it, give it a rule."
    ]
    for finding in columns:
        lines += [f"    {line}" for line in form.lines(_entries(finding))]
    return lines


def print_unmasked(
    console: Console,
    verdict: PreScanVerdictView,
    *,
    entries: EntryForm | None = None,
) -> None:
    """Print the block for `verdict`, nothing when it names nothing.

    `entries` asks for the entries that confirm a column, in the form of the pipeline file
    (`decoy validate`); `decoy run` points there instead."""
    lines: list[tuple[bool, str]] = []
    if verdict.status == "not_run":
        lines.append((True, NOT_RUN_LINE))
    columns = [f for f in verdict.findings if f.column]
    if columns:
        count = len(columns)
        noun = "column is" if count == 1 else "columns are"
        lines.append((True, f"{count} sensitive-looking {noun} not fully masked:"))
        shown = columns[:MAX_ROWS]
        lines += [(False, row) for row in _rows(shown)]
        if count > MAX_ROWS:
            lines.append((False, f"  and {count - MAX_ROWS} more"))
        if entries is None:
            lines.append((False, RUN_HOW))
        else:
            lines += [(False, line) for line in _how_with_entries(shown, entries)]
    lines += [
        (True, f"{_shown(f.table)} was not checked for unmasked sensitive columns.")
        for f in verdict.findings
        if not f.column
    ]
    for notice, line in lines:
        # `Text`, so a name is printed as it is: Rich reads markup and emoji codes in a string.
        # `soft_wrap` keeps a printed entry on one line, so it can be pasted.
        parts = (warn("notice:"), Text(line)) if notice else (Text(line),)
        console.print(*parts, soft_wrap=True)


def passed_through_sentence(table: str, column: str, kind: str, rows: int) -> str:
    """One line of what a written, passed-through column holds: names, a kind and a count."""
    what = "an email address" if kind == "email" else f"an {KIND_NAMES[kind]}"
    where = "1 row" if rows == 1 else f"{rows} rows"
    return f"table {table}, column {column} is passed through and holds {what} in {where}"
