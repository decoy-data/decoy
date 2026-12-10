"""Name a saved scan for `decoy scan diff`: a file, `-`, or a record in the library.

A text that is not an existing file and names a scan record (`scan-set/latest`, `scan-set/latest~1`,
a ref such as `scan-set/baseline/x`, an id or an id prefix) is turned into the path of that
record's object file, which `load_scan_set` then reads (the one saved-scan reader). `--latest` is
the newest scan record and the one before it with the same table set.

Errors carry fixed text only: the typed text is never echoed.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from decoy.cli.io import LayoutError, ScanSetFormatError

LATEST_OPTION: Any = typer.Option(
    False,
    "--latest",
    help="Compare the two newest scan records of the library (OLD and NEW are left out).",
)
DIFF_LIBRARY_OPTION: Any = typer.Option(
    None,
    "--library",
    metavar="DIR",
    help="Library folder that holds scan records (default: the project's .decoy).",
)

if TYPE_CHECKING:
    from decoy.cli.library import Library

KIND = "scan-set"
_NO_LIBRARY = "no library is available here to read a scan record from"
_NO_RECORD = "no scan record matches that id or ref (or the id is ambiguous)"
_FEW = "the library holds fewer than two scan records with the same tables"


def _open(flag: str | None) -> Library:
    from decoy.cli.library import LibraryError, open_library, resolve_root

    failed = False
    try:
        found = resolve_root(flag=flag)
        library = open_library(found.path) if found.records else None
    except (LayoutError, LibraryError):
        failed = True
        library = None
    if failed or library is None:
        raise ScanSetFormatError(_NO_LIBRARY)
    return library


def _names_a_record(text: str) -> bool:
    from decoy.cli.library import record_prefix

    return text.startswith(f"{KIND}/") or record_prefix(text) is not None


def saved_scan_path(text: str, library: str | None) -> str:
    """The text itself for `-` or an existing file; else the object path of the record it names.

    The record is read once through `Library.get` (id rule, version and kind checks) before its
    path is handed to the one saved-scan reader.
    """
    if text == "-" or Path(text).exists() or not _names_a_record(text):
        return text
    from decoy.cli.library import LibraryError, TargetError, resolve_target

    lib = _open(library)
    found: Path | None = None
    try:
        record_id = resolve_target(lib, text)
        if lib.get(record_id).kind == KIND:
            found = lib.object_path(record_id)
    except (TargetError, LibraryError):
        found = None
    if found is None:
        raise ScanSetFormatError(_NO_RECORD)
    return str(found)


def latest_pair(library: str | None) -> tuple[str, str]:
    """(older, newer) object paths: the newest scan record and the one before it that scanned
    the same tables. A rescan after a column change keeps the table set, so they pair."""
    lib = _open(library)
    rows = lib.rows(kind=KIND)
    if not rows:
        raise ScanSetFormatError(_FEW)
    newest = rows[-1]
    same = [r for r in rows if r.tables == newest.tables]
    if len(same) < 2:
        raise ScanSetFormatError(_FEW)
    paths = [lib.object_path(r.id) for r in (same[-2], same[-1])]
    if None in paths:
        raise ScanSetFormatError(_FEW)
    return str(paths[0]), str(paths[1])


def resolve_pair(
    old: str | None, new: str | None, latest: bool, library: str | None
) -> tuple[str, str]:
    """The two saved scans of `decoy scan diff` as readable paths (or `-`).

    The caller has checked that exactly one of `--latest` and OLD with NEW was given. Raises
    `ScanSetFormatError` for a record that cannot be found.
    """
    if latest:
        return latest_pair(library)
    assert old is not None and new is not None
    return saved_scan_path(old, library), saved_scan_path(new, library)
