"""What the harness checks about one run while it runs: its temp folder and its captured output.

A temp folder must be private before the job starts and empty after it ends. The files in it are
counted while the job runs, so a job that should have used it can be told from one that never did.

Captured output is searched for the values that a mask run replaces, with the one QA sweep and the
rule that the Synthea end-to-end tests use. A stream that holds such a value is not kept on disk:
the record names the stream and the reason, never the text.
"""

from __future__ import annotations

import csv
import json
import os
import stat
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.qa.corpus.synthea import ENCOUNTERS, REGISTRY, ROOTS
from scripts.qa.io import PRIVATE_DIR
from scripts.qa.sweep import RefusalSet, load_registry, sweep

# What became of a captured stream. Only a `kept` one is on disk.
KEPT = "kept"
SOURCE_VALUE = "source-value"
TOO_LARGE = "too-large"  # it was cut, so nobody can say what the rest held

# The columns whose values identify a person or a visit. No run may print one, whatever its own
# pipeline does with the column.
_OWN = {
    ROOTS: (
        "Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN",
        "ADDRESS", "CITY", "ZIP",
    ),
    ENCOUNTERS: ("Id", "START", "STOP"),
}  # fmt: skip
REFUSED_COLUMNS = {
    table.name: _OWN.get(table.name, ())
    + tuple(key.column for key in table.foreign_keys if key.parent in _OWN)
    for table in REGISTRY
}


# --- the temp folder --------------------------------------------------------------------------


@dataclass(frozen=True)
class TempUse:
    """What one run did with its temp folder."""

    private: bool  # as the job found it
    peak_files: int  # the most files seen in it at once
    left_empty: bool


class PeakFiles:
    """Counts the files below a folder each time it is called, and keeps the highest count."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.peak = 0

    def __call__(self) -> None:
        # `os.walk` skips a folder that is removed while it reads.
        self.peak = max(self.peak, sum(len(files) for _, _, files in os.walk(self.folder)))


def is_private(folder: Path) -> bool:
    info = os.lstat(folder)
    return stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == PRIVATE_DIR


def is_empty(folder: Path) -> bool:
    try:
        return not os.listdir(folder)
    except OSError:  # removed, replaced or closed by the job: not as it was given
        return False


def temp_problems(temp: TempUse, *, uses_scratch: bool) -> tuple[str, ...]:
    checks = {
        "temp-private": temp.private,
        "temp-empty": temp.left_empty,
        "temp-used": temp.peak_files > 0 or not uses_scratch,
    }
    return tuple(name for name, passed in checks.items() if not passed)


# --- the captured output ----------------------------------------------------------------------


def source_values(tier: Path) -> set[str]:
    """Every distinct non-empty value of the refused columns in one tier's files."""
    found: set[str] = set()
    for table, columns in REFUSED_COLUMNS.items():
        path = tier / f"{table}.csv"
        if columns and path.is_file():
            with path.open(encoding="utf-8", newline="") as lines:
                for row in csv.DictReader(lines):
                    found.update(row.get(column) or "" for column in columns)
    return found - {""}


def _strings(node: object) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, Mapping):
        for key, value in node.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _with_decoded(text: str) -> str:
    """The text, and the strings of a JSON document as they read once its escapes are undone. An
    escape hides an accented name, and glues itself to the word after it."""
    try:
        document = json.loads(text)
    except ValueError:
        return text
    return "\n".join([text, *_strings(document)])


def capture_state(surface: str, text: str, refusal: RefusalSet, limit: int) -> str:
    """What may be done with one stream (`stdout` or `stderr`): one of the three words above."""
    if len(text.encode("utf-8")) > limit:
        return TOO_LARGE
    if not text:
        return KEPT
    blob = _with_decoded(text).encode("utf-8")
    leaks = sweep({surface: (surface, blob)}, (), load_registry(), refusal)
    return SOURCE_VALUE if leaks else KEPT
