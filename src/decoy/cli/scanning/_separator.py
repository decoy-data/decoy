"""The warning for a CSV that looks separated by another character.

A file read with the wrong delimiter comes back as one column whose name holds the real one, and
then nothing is reported as PII. The scan does not guess a delimiter and does not refuse: it says
what it saw and which setting reads the file.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy.ui.output import OutputMode, OutputState
from decoy.ui.theme import warn

# character: (as a header holds it, as a file is separated by it, the setting that reads it)
_SEPARATORS = {
    ",": ("a comma", "commas", 'name it .csv, or set delimiter: ","'),
    ";": ("';'", "semicolons", 'set delimiter: ";"'),
    "\t": ("a tab", "tabs", 'name it .tsv, or set delimiter: "\\t"'),
    "|": ("'|'", "pipes", 'set delimiter: "|"'),
}


def separator_in(name: str, used: str = ",") -> tuple[str, str, str] | None:
    """(what the header holds, what the file is separated by, the setting that reads it) when
    `name` holds a separator other than `used`."""
    found = next((c for c in _SEPARATORS if c != used and c in name), None)
    return None if found is None or used not in _SEPARATORS else _SEPARATORS[found]


def separator_warnings(core: Mapping[str, Any]) -> list[str]:
    """One line per CSV table whose header line reads as one name that holds a separator.

    Only a header of the file is judged: with `has_header: false` the names are the user's own.
    """
    lines = []
    for table in core["tables"]:
        source = table["descriptor"]
        headed = source.get("format") == "csv" and source.get("has_header") is not False
        if not headed or len(table["fields"]) != 1:
            continue
        used = str(source.get("delimiter") or ",")
        name = str(table["fields"][0]["name"])
        found = separator_in(name, used)
        if found is None:
            continue
        held, others, setting = found
        expected = _SEPARATORS[used][1]
        lines.append(
            f"table {table['name']!r}: its one column name holds {held}, so the file may be "
            f"separated by {others} and not by {expected}. Only that one column was checked. Save "
            f"the file with {expected}, or {setting} on its source in the pipeline."
        )
    return lines


def warn_separators(state: OutputState, core: Mapping[str, Any]) -> None:
    if state.mode is OutputMode.quiet:
        return
    for line in separator_warnings(core):
        state.err_console.print(warn("warning:"), line, markup=False, soft_wrap=True)
