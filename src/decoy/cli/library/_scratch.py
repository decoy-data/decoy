"""Library scratch: the only Decoy area that holds rows (plan 4.6, 4.7, 3 "Protected scratch"; L1d).

Every directory here comes from the engine's one row-directory allocator (L0, public):
`decoy_engine.open_protected_dir` for `scratch/` itself, reopened and checked on every command (an
empty too-open one is tightened, a too-open one with files in it is refused), and per allocation
either `protected_scratch_dir` (a fresh directory removed on every exit: `delete_on_exit` staging)
or `open_protected_dir` at `<owner>-<invocation_id>` (kept until its TTL: sample output). The
engine creates them owner-only from their first instant (POSIX 0700; a protected DACL on Windows)
and fails closed with `scratch_acl_failed` or `scratch_unsafe`: no directory is left and the
owner's block never runs, so no row is written. The CLI has no `mkdir`, `chmod` or `ctypes` here.

A fresh allocation is named by the engine: `<owner>-<invocation_id>-` plus 16 hex digits (the
engine adds a random token to every fresh directory), not the plan's bare `<owner>-<invocation_id>`.

Deletes are best effort, file by file (plan 4.7), through `_fs.clear_tree`: a linked `scratch/`
or folder is refused and a link inside is removed, never entered: a file another program holds open (a sample
open in Excel on Windows raises `PermissionError`) is skipped and reported under the engine's
`library_delete_skipped` warning code, never raised; the next cleanup removes it. `.decoy/.gitignore`
ignores `scratch/` (written by `Library.prepare` before `scratch/` exists).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from decoy_engine import DecoyError, open_protected_dir, protected_scratch_dir
from decoy_engine.reasons import runtime, warning

from decoy._private_file import PrivateFileError, advisory_lock_available, lock_exclusive
from decoy.cli.io import LayoutWarning
from decoy.cli.library._errors import (
    LIBRARY_PATH_UNSAFE,
    LIBRARY_WRITE_FAILED,
    LibraryError,
    library_error,
)
from decoy.cli.library._fs import (
    Entry,
    clear_tree,
    entries,
    kind_of,
    read_capped,
    remove_file,
    replace_file,
)
from decoy.cli.library._paths import SCRATCH

if TYPE_CHECKING:
    from decoy.cli.library._store import Library

__all__ = [
    "EXPIRES_FILE",
    "DeleteReport",
    "ScratchAllocation",
    "allocate",
    "clean_all",
    "delete_tree",
    "sweep_expired",
]

# A kept allocation records when it expires, in UTC, so the next command that touches the library
# can remove it. The file is the record: a folder with no valid one is never swept.
EXPIRES_FILE = "expires-at"
_STAMP = "%Y-%m-%dT%H:%M:%SZ"
_MAX_STAMP_BYTES = 64
SWEEP_LIMIT = 32  # folders one command removes; the rest wait for the next

_OWNER = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_ENGINE_CODES = frozenset({runtime.SCRATCH_ACL_FAILED, runtime.SCRATCH_UNSAFE})


@dataclass(frozen=True)
class DeleteReport:
    """`skipped` names the files left behind, relative to the deleted folder; `code` is the
    engine's `library_delete_skipped` when there are any."""

    removed: int
    skipped: tuple[str, ...]

    @property
    def code(self) -> str | None:
        return warning.LIBRARY_DELETE_SKIPPED if self.skipped else None


@dataclass
class ScratchAllocation:
    """One allocation. `report` and `skipped` are set when a delete-on-exit block ends."""

    path: Path
    kept: bool
    root: Path
    report: DeleteReport | None = field(default=None)
    # Layout warnings from preparing the library (a `.gitignore` it could not write), for the
    # caller to print: the allocation is the first thing a scratch user holds.
    warnings: tuple[LayoutWarning, ...] = ()

    @property
    def skipped(self) -> tuple[str, ...]:
        return self.report.skipped if self.report is not None else ()

    def write(self, name: str, data: bytes) -> None:
        """Write one file in the allocation, 0600 through the atomic writer."""
        replace_file(self.root, self.path, name, data, tmp_dir=self.path)


def delete_tree(root: Path, folder: Path) -> DeleteReport:
    """Remove `folder` file by file through `_fs.clear_tree`; skip and report what cannot be
    removed. Never raises for a file that is held open; a linked folder is refused."""
    removed, skipped = clear_tree(root, folder)
    return DeleteReport(removed, skipped)


def _scratch_root(library: Library) -> Path:
    library.prepare()  # the root and its .gitignore come first, so scratch/ is never committed
    return _opened(library.root, library.root / SCRATCH)


def _engine_failure(exc: BaseException) -> LibraryError:
    code = getattr(exc, "code", None)
    if isinstance(exc, DecoyError) and code in _ENGINE_CODES:
        return library_error(str(code), exc)
    return library_error(LIBRARY_WRITE_FAILED, exc)


def _opened(root: Path, path: Path) -> Path:
    """The engine's protected folder at `path`, after `_fs` judged every folder up to it: a
    link or non-folder there is `library_path_unsafe` before the engine opens anything."""
    if kind_of(root, path) not in (None, "dir"):
        raise LibraryError(LIBRARY_PATH_UNSAFE)
    failure: BaseException | None = None
    try:
        return open_protected_dir(path, create=True)
    except (DecoyError, OSError) as exc:
        failure = exc
    raise _engine_failure(failure or OSError())


@contextmanager
def allocate(
    library: Library, owner: str, invocation_id: str, ttl: timedelta | None
) -> Iterator[ScratchAllocation]:
    """See `Library.scratch`."""
    if not _OWNER.fullmatch(owner) or "/" in invocation_id or os.sep in invocation_id:
        raise ValueError("owner must match [a-z0-9][a-z0-9-]{0,31}")
    scratch = _scratch_root(library)
    sweep_expired(library)
    name = f"{owner}-{invocation_id}"
    if ttl is not None:
        kept = ScratchAllocation(
            _opened(library.root, scratch / name), kept=True, root=library.root,
            warnings=library.layout_warnings,
        )  # fmt: skip
        stamp = (datetime.now(timezone.utc) + ttl).strftime(_STAMP)
        kept.write(EXPIRES_FILE, stamp.encode("ascii"))
        held = _claim(kept.path)
        try:
            yield kept
        finally:
            _release(held)
        return
    failure: BaseException | None = None
    fresh = None
    try:
        fresh = protected_scratch_dir(scratch, f"{name}-")
        path = fresh.__enter__()
    except (DecoyError, OSError) as exc:
        failure = exc
    if failure is not None or fresh is None:
        raise _engine_failure(failure or OSError())
    alloc = ScratchAllocation(path, kept=False, root=library.root, warnings=library.layout_warnings)
    try:
        yield alloc
    finally:
        alloc.report = delete_tree(library.root, path)  # held-open files, then the engine
        fresh.__exit__(None, None, None)


def _claim(folder: Path) -> int | None:
    """Lock a kept folder's expiry file, which marks the folder as in use; the lock's descriptor,
    or None where there is no advisory lock or another process holds it."""
    if not advisory_lock_available():
        return None
    try:
        return lock_exclusive(folder / EXPIRES_FILE)
    except PrivateFileError:
        return None


def _release(held: int | None) -> None:
    if held is not None:
        os.close(held)


def sweep_expired(library: Library, *, now: datetime | None = None) -> list[str]:
    """Remove the kept allocations whose recorded expiry has passed; return their names.

    Runs when a command opens scratch or stores a record, so a value-bearing allocation (a scan
    detail file) does not outlive its TTL. Only a folder with a valid `EXPIRES_FILE` is judged:
    staging folders and anything else under `scratch/` are left for `decoy library clean`. Best
    effort: a folder that cannot be removed now, or that a running command holds, is tried again
    by the next command, one call removes at most `SWEEP_LIMIT`, and no fault here ever fails
    the command that triggered the sweep.
    """
    scratch = library.root / SCRATCH
    removed: list[str] = []
    try:
        if kind_of(library.root, scratch) != "dir":
            return removed
        moment = now or datetime.now(timezone.utc)
        for entry in entries(library.root, scratch) or []:
            if len(removed) >= SWEEP_LIMIT:
                break
            if entry.kind != "dir" or not _expired(library.root, entry.path, moment):
                continue
            held = _claim(entry.path)
            if held is None and advisory_lock_available():
                continue  # in use
            try:
                delete_tree(library.root, entry.path)
                removed.append(entry.name)
            finally:
                _release(held)
    except (LibraryError, OSError):
        return removed
    return removed


def _expired(root: Path, folder: Path, now: datetime) -> bool:
    data = read_capped(root, folder / EXPIRES_FILE, _MAX_STAMP_BYTES)
    if data is None:
        return False
    try:
        text = data.decode("ascii").strip()  # an editor's newline is not part of the time
        return datetime.strptime(text, _STAMP).replace(tzinfo=timezone.utc) <= now
    except (UnicodeDecodeError, ValueError):
        return False


def clean_preview(library: Library) -> list[Entry]:
    """Every entry of `scratch/`, judged without following it (`decoy library clean`).

    Empty when there is no `scratch/`; `library_path_unsafe` when `scratch/` is a link or not a
    folder; `library_lock_unavailable` for a degraded library, which `clean --yes` cannot lock.
    """
    from decoy.cli.library._errors import LIBRARY_LOCK_UNAVAILABLE

    scratch = library.root / SCRATCH
    if kind_of(library.root, scratch) is None:
        return []
    found = entries(library.root, scratch) or []
    if found and library.degraded is not None:
        raise LibraryError(LIBRARY_LOCK_UNAVAILABLE)
    return found


def clean_all(library: Library) -> list[tuple[str, DeleteReport]]:
    """Remove everything under `scratch/`, entry by entry, under the library lock
    (`decoy library clean --yes`). A link is removed as an entry, never followed; a real folder
    is cleared through `_fs.clear_tree`. Returns each entry's name and what was left behind.
    Raises `LibraryError` (`library_path_unsafe`, `library_lock_unavailable`, `library_busy`)."""
    from decoy.cli.library import _index

    results: list[tuple[str, DeleteReport]] = []
    found = clean_preview(library)
    if not found:
        return results
    with _index.locked(library.library_dir):
        for entry in clean_preview(library):
            if entry.kind == "dir":
                results.append((entry.name, delete_tree(library.root, entry.path)))
                continue
            report = DeleteReport(0, (entry.name,))
            try:
                if remove_file(library.root, entry.path, inode=entry.inode):
                    report = DeleteReport(1, ())
            except LibraryError as exc:
                if exc.code == LIBRARY_PATH_UNSAFE:
                    raise
            results.append((entry.name, report))
    return results
