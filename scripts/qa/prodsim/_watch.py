"""What the harness checks about one run while it runs: its temp folder and its captured output.

A temp folder must be private before the job starts and empty after it ends. The files in it are
counted while the job runs, so a job that should have used it can be told from one that never did.

Captured output is searched for the run's key and for the values that a mask run replaces, with the
one QA sweep. A stream that holds one is not kept on disk: the record names the stream and the
reason, never the text.
"""

from __future__ import annotations

import csv
import json
import os
import stat
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.qa.corpus.synthea import ENCOUNTERS, REGISTRY, ROOTS
from scripts.qa.io import PRIVATE_DIR
from scripts.qa.sweep import Sets, canonical, load_registry, read_needles, sweep

# What became of a captured stream. Only a `kept` one is on disk.
KEPT = "kept"
SOURCE_VALUE = "source-value"
KEY = "key"
LEAKS = frozenset({SOURCE_VALUE, KEY})
TOO_LARGE = "too-large"  # it was cut, so nobody can say what the rest held

# Where a run summary holds a count: the `--json` envelope of `decoy run` and its `result`
# document. `*` is any item of a list. A count can equal a source value by chance, so these are the
# only numbers that are not searched for.
COUNT_PATHS = frozenset(
    {
        ("rows",),
        ("tables", "*", "rows"),
        ("result", "tables", "*", "rows_out"),
        ("result", "tables", "*", "row_errors"),
        ("result", "warnings", "*", "count"),
        *(("result", "checks", "*", "counts", n) for n in ("pass", "warning", "fail", "error")),
    }
)

# The same for a library record: the counts and measures of the evidence and run-result payloads.
# `*` stands for any table or file name too.
RECORD_COUNT_PATHS = frozenset(
    {
        ("labels", "exit_code"),
        ("payload", "row_counts", "*"),
        ("payload", "tables", "*", "rows_out"),
        ("payload", "tables", "*", "row_errors"),
        ("payload", "warnings", "*", "count"),
        *(("payload", "checks", "*", "counts", n) for n in ("pass", "warning", "fail", "error")),
        ("payload", "input_fingerprints", "*", "size_bytes"),
        ("payload", "output_fingerprints", "*", "size_bytes"),
        ("payload", "timings", "*", "elapsed_ms"),
        ("payload", "timings", "*", "peak_memory_delta_kb"),
    }
)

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

    folder: Path
    private: bool  # as the job found it
    peak_files: int  # the most files seen in it at once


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
    """Called when the whole pass has ended, so a file from another job counts as left behind."""
    checks = {
        "temp-private": temp.private,
        "temp-empty": is_empty(temp.folder),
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


class _Int(str):
    """A JSON integer, as the text spells it."""


class _Float(str):
    """A JSON number with a point or an exponent, as the text spells it."""


def _document(text: str) -> object:
    try:
        return json.loads(text, parse_int=_Int, parse_float=_Float)
    except (ValueError, RecursionError):
        return None


def _counted(at: tuple[str, ...], counts: Collection[tuple[str, ...]]) -> bool:
    return any(
        len(path) == len(at) and all(want in ("*", part) for want, part in zip(path, at))
        for path in counts
    )


def _scalars(
    value: object, counts: Collection[tuple[str, ...]], path: tuple[str, ...] = ()
) -> Iterator[str]:
    """Every key, string and number of a JSON document, but for the counts. A number is given as
    it is spelled, and a float in its canonical form too: a source may hold either."""
    if isinstance(value, Mapping):
        for name, member in value.items():
            yield str(name)
            at = (*path, str(name))
            if not (isinstance(member, _Int) and _counted(at, counts)):
                yield from _scalars(member, counts, at)
    elif isinstance(value, list):
        for member in value:
            yield from _scalars(member, counts, (*path, "*"))
    elif isinstance(value, str):
        yield str(value)
        if isinstance(value, _Float):
            yield canonical(float(value))


def _readable(text: str, counts: Collection[tuple[str, ...]]) -> Iterator[str]:
    """What a person reads in the text: the scalars of a JSON document or JSON line with their
    escapes undone, and every other line as it is. An escape hides an accented name, and glues
    itself to the word after it."""
    whole = _document(text)
    if whole is not None:
        yield from _scalars(whole, counts)
        return
    for line in text.splitlines():
        found = _document(line)
        yield from [line] if found is None else _scalars(found, counts)


def capture_state(
    surface: str,
    text: str,
    refusal: Sets,
    key: str,
    limit: int,
    counts: Collection[tuple[str, ...]] = COUNT_PATHS,
) -> str:
    """What may be done with one text of a run: one of the four words above. `surface` is `stdout`
    or `stderr`, and `counts` says where a JSON document holds a count.

    The sweep skips a bare number in the raw text of stdout, which prints row counts. The readable
    text is swept by the stderr rule, which skips nothing: it holds every number but the counts."""
    if len(text.encode("utf-8")) > limit:
        return TOO_LARGE
    if not text:
        return KEPT
    readable = "\n".join(_readable(text, counts)).encode("utf-8", "replace")
    captures = {"raw": (surface, text.encode("utf-8")), "readable": ("stderr", readable)}
    leaks = sweep(captures, read_needles(key), load_registry(), refusal)
    if any(leak.coordinate.startswith("n") for leak in leaks):
        return KEY
    return SOURCE_VALUE if leaks else KEPT
