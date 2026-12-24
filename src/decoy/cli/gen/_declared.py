"""Declared column types for `decoy fit`: `--integer`, `--decimal`, `--date`, `--text`.

Pattern source: declared column types on a CSV read (pyarrow `ConvertOptions(column_types=)`,
DuckDB `read_csv(types=)`): the column is read as text and cast by its declared type, and a cell
that does not fit is an error. The cast is the engine's declared-casting parser, so `fit` and
`run` read a declared value by one rule.

This module imports no pandas: a frame is taken as its mapping of column name to column.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from decoy import operands
from decoy._safe_messages import name_text, token_text
from decoy._safe_slots import count_slot
from decoy.cli.usage import date_flag_column

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

# Each flag is one declared-casting column contract: its parse format. `--date` with a format
# and `--decimal` with a precision add to the row.
FLAG_FORMATS: Mapping[str, str] = {
    "--integer": "integer/ascii/v1",
    "--decimal": "decimal/plain/v1",
    "--date": "date/iso8601/v1",
    "--text": "string/exact/v1",
}
_PRECISION_SCALE = re.compile(r"([0-9]{1,2}),([0-9]{1,2})")
# The calendar days a pandas nanosecond timestamp can hold.
_NS_FIRST = date(1677, 9, 22)
_NS_LAST = date(2262, 4, 11)


@dataclass(frozen=True)
class DeclaredColumn:
    """One declaration. `position` counts the uses of `flag` from 1."""

    flag: str
    position: int
    column: str
    spec: Mapping[str, Any]


@dataclass(frozen=True)
class DeclaredFailure:
    """The first declared column with cells outside its type: a reason code, positions and the
    declared `column` (the operand, so shown only through `header_name`), never a cell.
    `first_row` counts records after the header from 1."""

    flag: str
    position: int
    reason: str
    invalid_cells: int
    first_row: int
    column: str


def declared_column(flag: str, position: int, operand: str) -> DeclaredColumn | None:
    """The column a flag operand declares, or None when the operand or its format is refused."""
    from decoy_engine import DecoyError
    from decoy_engine.declared_casting import validate_format_spec

    column, spec = operand, {"id": FLAG_FORMATS[flag]}
    if flag == "--decimal":
        column, _, sizes = operand.rpartition("=")
        matched = _PRECISION_SCALE.fullmatch(sizes)
        if matched is None:
            return None
        spec.update(precision=int(matched[1]), scale=int(matched[2]))
    elif flag == "--date":
        column = date_flag_column(operand)
        if "=" in operand:
            spec = {"id": "date/strptime/v1", "format": operand.rpartition("=")[2]}
    if not column.strip():
        return None
    try:
        validate_format_spec(spec)
    except DecoyError:
        return None
    return DeclaredColumn(flag, position, column, spec)


def apply_declared(
    frame: MutableMapping[str, Any], declared: Sequence[DeclaredColumn]
) -> DeclaredFailure | None:
    """Cast each declared column of `frame`, whose declared columns were read as text, in place.

    A missing cell stays missing. Returns the failure of the first column with a cell outside its
    type, and raises nothing for data, so no exception ever holds a cell.
    """
    if not declared:  # a fit without the flags must not load the casting package
        return None
    from decoy_engine.declared_casting import compile_parser

    for entry in declared:
        if entry.flag == "--text":
            continue
        parse = compile_parser(entry.spec)
        values: list[Any] = []
        bad: list[tuple[int, str]] = []
        for row, cell in enumerate(frame[entry.column].tolist(), start=1):
            if not isinstance(cell, str):  # a missing cell
                values.append(None)
                continue
            outcome = parse(cell)
            if not outcome.ok:
                bad.append((row, str(outcome.reason)))
            values.append(outcome.value)
        if bad:
            row, reason = bad[0]
            return DeclaredFailure(entry.flag, entry.position, reason, len(bad), row, entry.column)
        _store(frame, entry, values)
    return None


def _store(frame: MutableMapping[str, Any], entry: DeclaredColumn, values: list[Any]) -> None:
    """Put the parsed values back in the dtype today's read gives the column."""
    missing = any(v is None for v in values)
    if entry.flag == "--date":
        # Checked before any cast: a date past the pandas range stays a `datetime.date` cell,
        # which the engine also reads as a date column.
        in_range = all(v is None or _NS_FIRST <= v <= _NS_LAST for v in values)
        dtype = "datetime64[ns]" if in_range else "object"
    elif entry.flag == "--decimal":
        values = [None if v is None else float(v) for v in values]
        dtype = "float64"
    else:
        dtype = "float64" if missing else "int64"
    frame[entry.column] = values
    frame[entry.column] = frame[entry.column].astype(dtype)


def header_name(header: Sequence[str], name: str) -> operands.Owned | None:
    """The header cell equal to `name`, marked as read from the file, else None.

    The one way a fit refusal comes to show a column name: what is marked is the header's own
    cell, never the operand, and the display rule still applies where it is shown.
    """
    for cell in header:
        if cell == name:
            return operands.owned(cell)
    return None


def column_text(shown: operands.Owned | None) -> SafeText:
    """The word for a column in a sentence: `<withheld>` when there is none to show."""
    return name_text(shown or "")


def declared_failure_text(failure: DeclaredFailure, shown: operands.Owned | None) -> SafeText:
    """The sentence of a cell refusal: the flag, the position of the declaration and the column."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{flag} column {position} ({column}) has cells that do not fit its declared type.",
            texts={"flag": token_text(failure.flag), "column": column_text(shown)},
            counts={"position": count_slot(failure.position)},
        ),
    )
