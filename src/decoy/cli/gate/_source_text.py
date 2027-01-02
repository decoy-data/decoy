"""What to do about a source file and a job that do not match.

Names shown are the job's own. A column of the file is given by its position, never by its header
name: a file without a header row has data there.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from decoy._safe_slots import count_slot, name_slot, token_slot
from decoy.cli.gate._place import config_place
from decoy.cli.gate._source_refusal import source_file_refusal

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def source_line(
    exc: Exception, raw: dict[str, Any], base_dir: Path, fallback: str | None
) -> "SafeText | None":
    """The text of a source refusal: what to do, where the job file can answer, else the line
    every command shows for a refused source (which names `exc.table`, else `fallback`)."""
    return source_file_text(exc, raw, base_dir) or source_file_refusal(
        exc, getattr(exc, "table", None) or fallback
    )


def source_file_text(exc: Exception, raw: dict[str, Any], base_dir: Path) -> "SafeText | None":
    """The message for a source refusal the job file can answer, led to its code as the schema
    refusals are, else None."""
    from decoy_engine.safe_output import SafeText

    said = _said(exc, raw, base_dir)
    if said is None:
        return None
    code = token_slot(str(getattr(exc, "code", "")))
    return _typed(
        SafeText.literal_template("{said} [{code}]", texts={"said": said}, names={"code": code})
    )


def _said(exc: Exception, raw: dict[str, Any], base_dir: Path) -> "SafeText | None":
    """What to do, for the codes this module answers."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    code, table = str(getattr(exc, "code", "")), getattr(exc, "table", None)
    if not isinstance(table, str):
        return None
    names = {"table": name_slot(table)}
    if code in (
        str(reasons.runtime.FIXED_WIDTH_PARSE_ERROR),
        str(reasons.runtime.FIXED_WIDTH_RECORD_OVERLONG),
    ):
        return _fixed_width(exc, names, code == str(reasons.runtime.FIXED_WIDTH_RECORD_OVERLONG))
    if code in (
        str(reasons.runtime.FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK),
        str(reasons.runtime.FIXED_WIDTH_BYTE_POSITIONS),
    ):
        return _framing(exc, names, code == str(reasons.runtime.FIXED_WIDTH_BYTE_POSITIONS))
    if code == str(reasons.config.SOURCE_FILE_UNDECLARED_COLUMN):
        return _no_rule(raw, base_dir, table)
    if code == str(reasons.config.SOURCE_FILE_DECLARED_COLUMN_MISSING):
        return _not_in_the_file(exc, raw, table)
    if code == str(reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH):
        return _typed(
            SafeText.literal_template(
                "Table '{table}': a row in the source file has a different number of cells than "
                "the file has columns. Look for a missing delimiter, or for a delimiter inside "
                "a value that has no quotes around it.",
                names=names,
            )
        )
    return None


def _fixed_width(exc: Exception, names: dict[str, Any], overlong: bool) -> "SafeText | None":
    """Where a fixed-width line stops matching its layout: the engine's position facts."""
    from decoy_engine.safe_output import SafeText

    line, column = getattr(exc, "line", None), getattr(exc, "column", None)
    expected = getattr(exc, "expected_length", None)
    found = getattr(exc, "found_length", None)
    if line is None:
        return None
    counts = {"line": count_slot(line)}
    if expected is not None and found is not None:  # a wrong length: no one column is at fault
        counts |= {"expected": count_slot(expected), "found": count_slot(found)}
        return _typed(_overlong(names, counts) if overlong else _short(names, counts))
    if column is None:
        return _typed(
            SafeText.literal_template(
                "Table '{table}', line {line}: the line cannot be read as the layout describes it.",
                names=names,
                counts=counts,
            )
        )
    return _typed(
        SafeText.literal_template(
            "Table '{table}', line {line}, column '{column}': the value cannot be read as the "
            "column's type. Check the value and the `type` in `layout`.",
            names={**names, "column": name_slot(column)},
            counts=counts,
        )
    )


def _framing(exc: Exception, names: dict[str, Any], bytes_: bool) -> "SafeText | None":
    """A fixed-width line whose framing the layout does not allow: the line the engine names, and
    what to do. The engine's message holds the position and never a character."""
    from decoy_engine.safe_output import SafeText

    line = getattr(exc, "line", None)
    if line is None:
        return None
    counts = {"line": count_slot(line)}
    if bytes_:
        return _typed(
            SafeText.literal_template(
                "Table '{table}', line {line}: every line has the same length in bytes but not in "
                "characters, so the file may be laid out by byte positions. `start` and `width` in "
                "`layout` count characters. Save the file with positions in characters, or set "
                "`exact_record_width: false` in `layout`.",
                names=names,
                counts=counts,
            )
        )
    return _typed(
        SafeText.literal_template(
            "Table '{table}', line {line}: a character that is not a space is before the first "
            "column, between two columns or after the last one. Fix the line, declare the field "
            "as a column in `layout`, or set `exact_record_width: false` in `layout`.",
            names=names,
            counts=counts,
        )
    )


def _overlong(names: dict[str, Any], counts: dict[str, Any]) -> object:
    from decoy_engine.safe_output import SafeText

    return SafeText.literal_template(
        "Table '{table}', line {line}: the line has {found} characters and the layout allows "
        "{expected}. Remove the extra characters, or correct the widths in `layout`.",
        names=names,
        counts=counts,
    )


def _short(names: dict[str, Any], counts: dict[str, Any]) -> object:
    from decoy_engine.safe_output import SafeText

    return SafeText.literal_template(
        "Table '{table}', line {line}: the line has {found} characters and the layout needs "
        "{expected}. Add the missing characters, or correct the widths in `layout`.",
        names=names,
        counts=counts,
    )


def _typed(text: object) -> "SafeText":
    return cast("SafeText", text)


def _no_rule(raw: dict[str, Any], base_dir: Path, table: str) -> "SafeText | None":
    from decoy_engine.config import declared_column_places
    from decoy_engine.safe_output import SafeText

    header = _header(raw, base_dir, table)
    declared = declared_column_places(raw, table)
    position = next((i for i, name in enumerate(header, 1) if name not in declared), None)
    if position is None:
        return None
    names = {"table": name_slot(table)}
    counts = {"n": count_slot(position), "m": count_slot(len(header))}
    absent = _names_the_file_lacks(raw, table, header)
    if absent:
        names["name"] = name_slot(absent[0])
        return _typed(
            SafeText.literal_template(
                "Table '{table}': column {n} of {m} in the source file has no rule, and the job "
                "names '{name}', which the file does not have. Check the spelling of '{name}'.",
                names=names,
                counts=counts,
            )
        )
    return _typed(
        SafeText.literal_template(
            "Table '{table}': column {n} of {m} in the source file has no rule. Add a rule that "
            "masks it. Only if its values may stay readable: `strategy: passthrough`.",
            names=names,
            counts=counts,
        )
    )


def _not_in_the_file(exc: Exception, raw: dict[str, Any], table: str) -> "SafeText | None":
    from decoy_engine.safe_output import SafeText

    column = config_place(getattr(exc, "path", None), raw).column
    # A declared type can be the fault as well, and the catalog summary says so.
    if column is None or _entry(raw, table, column).get("logical_type") is not None:
        return None
    return _typed(
        SafeText.literal_template(
            "Table '{table}': the job lists column '{column}', and the source file has no such "
            "column. Fix the name or remove the entry.",
            names={"table": name_slot(table), "column": name_slot(column)},
        )
    )


def _table(raw: dict[str, Any], table: str) -> dict[str, Any]:
    for entry in raw.get("tables") or []:
        if isinstance(entry, dict) and entry.get("name") == table:
            return entry
    return {}


def _entry(raw: dict[str, Any], table: str, column: str) -> dict[str, Any]:
    for entry in _table(raw, table).get("columns") or []:
        if isinstance(entry, dict) and entry.get("name") == column:
            return entry
    return {}


def _header(raw: dict[str, Any], base_dir: Path, table: str) -> list[str]:
    """The columns of the table's source file, in file order; empty when they cannot be read."""
    from decoy_engine import DecoyError

    from decoy.cli.io import lazy_sources

    try:
        source = lazy_sources(raw, base_dir).get(table)
        return [] if source is None else list(source.schema.names)
    except (DecoyError, OSError, ValueError):
        return []


def _names_the_file_lacks(raw: dict[str, Any], table: str, header: list[str]) -> list[str]:
    """The job's columns of `table` that the file does not have, less those a transform makes."""
    from decoy_engine.plan.column_access import creates_own_target

    entry = _table(raw, table)
    columns = [c for c in entry.get("columns") or [] if isinstance(c, dict)]
    steps = [s for s in entry.get("transforms") or [] if isinstance(s, dict)]
    # A calculated column is rightly absent from the file, and only the engine knows which are.
    if any(s.get("op") == "derive" for s in steps) or any(map(creates_own_target, columns)):
        return []
    named = [c.get("name") for c in columns]
    return [n for n in named if isinstance(n, str) and n not in header]
