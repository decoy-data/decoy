"""What to do about a source file and a job that do not match.

Names shown are the job's own. A column of the file is given by its position, never by its header
name: a file without a header row has data there.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from decoy._safe_slots import count_slot, name_slot
from decoy.cli.gate._place import config_place
from decoy.cli.gate._source_refusal import source_file_refusal

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

# The two figures of the engine's own detail for an undeclared column. Only the digits are taken.
_POSITION = re.compile(r" column (\d+) of (\d+) \(\d+ undeclared\)")


def source_line(
    exc: Exception, raw: dict[str, Any], base_dir: Path, fallback: str | None
) -> "SafeText | None":
    """The text of a source refusal: what to do, where the job file can answer, else the line
    every command shows for a refused source (which names `exc.table`, else `fallback`)."""
    return source_file_text(exc, raw, base_dir) or source_file_refusal(
        exc, getattr(exc, "table", None) or fallback
    )


def source_file_text(exc: Exception, raw: dict[str, Any], base_dir: Path) -> "SafeText | None":
    """The message for a source refusal the job file can answer, else None."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    code, table = str(getattr(exc, "code", "")), getattr(exc, "table", None)
    if not isinstance(table, str):
        return None
    names = {"table": name_slot(table)}
    if code == str(reasons.config.SOURCE_FILE_UNDECLARED_COLUMN):
        return _no_rule(exc, raw, base_dir, table)
    if code == str(reasons.config.SOURCE_FILE_DECLARED_COLUMN_MISSING):
        return _not_in_the_file(exc, raw, table)
    if code == str(reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH):
        return _typed(
            SafeText.literal_template(
                "Table '{table}': a row in the source file has a different number of cells than "
                "the file has columns. Look for a delimiter inside a value that has no quotes "
                "around it.",
                names=names,
            )
        )
    return None


def _typed(text: object) -> "SafeText":
    return cast("SafeText", text)


def _no_rule(exc: Exception, raw: dict[str, Any], base_dir: Path, table: str) -> "SafeText | None":
    from decoy_engine.safe_output import SafeText

    found = _POSITION.search(str(exc))
    if found is None:
        return None
    names = {"table": name_slot(table)}
    counts = {"n": count_slot(int(found[1])), "m": count_slot(int(found[2]))}
    absent = _names_the_file_lacks(raw, base_dir, table)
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


def _names_the_file_lacks(raw: dict[str, Any], base_dir: Path, table: str) -> list[str]:
    """The job's columns of `table` that its source file does not have, less those a transform
    makes. Empty when the file's columns cannot be read."""
    from decoy_engine import DecoyError

    from decoy.cli.io import lazy_sources

    try:
        source = lazy_sources(raw, base_dir).get(table)
        if source is None:
            return []
        held = set(source.schema.names)
    except (DecoyError, OSError, ValueError):
        return []
    entry = _table(raw, table)
    made = {s.get("column") for s in entry.get("transforms") or [] if isinstance(s, dict)}
    named = [c.get("name") for c in entry.get("columns") or [] if isinstance(c, dict)]
    return [n for n in named if isinstance(n, str) and n not in held and n not in made]
