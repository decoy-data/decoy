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

# character: (how it is named, what to do instead of saving the file with commas)
_SEPARATORS = {
    ";": ("';'", 'set delimiter: ";"'),
    "\t": ("a tab", 'name it .tsv, or set delimiter: "\\t"'),
    "|": ("'|'", 'set delimiter: "|"'),
}


def separator_warnings(core: Mapping[str, Any]) -> list[str]:
    """One line per delimited table of the scan whose only column name holds a separator."""
    lines = []
    for table in core["tables"]:
        if table["descriptor"].get("format") != "csv" or len(table["fields"]) != 1:
            continue
        name = str(table["fields"][0]["name"])
        found = next((c for c in _SEPARATORS if c in name), None)
        if found is None:
            continue
        shown, setting = _SEPARATORS[found]
        lines.append(
            f"table {table['name']!r}: its one column name holds {shown}, so the file may be "
            f"separated by {shown} and not by commas. Only that one column was checked. Save the "
            f"file with commas, or {setting} on its source in the pipeline."
        )
    return lines


def warn_separators(state: OutputState, core: Mapping[str, Any]) -> None:
    if state.mode is OutputMode.quiet:
        return
    for line in separator_warnings(core):
        state.err_console.print(warn("warning:"), line, markup=False, soft_wrap=True)
