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

import contextlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from decoy_engine import DecoyError, open_protected_dir, protected_scratch_dir
from decoy_engine.fileaccess import CleanupLedger, create_protected_dir
from decoy_engine.reasons import runtime, warning

from decoy._private_file import (
    PRIVATE_BUSY,
    PrivateFileError,
    advisory_lock_available,
    lock_exclusive,
)
from decoy.cli.io import LayoutWarning
from decoy.cli.library._errors import (
    LIBRARY_LOCK_UNAVAILABLE,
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
    walk_tree,
)
from decoy.cli.library._paths import KEPT_OWNERS, KEPT_TTL, SCRATCH
from decoy.ui.output import setup_output
from decoy.ui.theme import warn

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
# The one rule for a kept folder's name, made and removed by it: a producer and a UUID4.
_KEPT_NAME = re.compile(
    rf"(?:{'|'.join(KEPT_OWNERS)})-"
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
_KEPT_TEXT = (
    "a library scratch folder was kept because its expiry cannot be read; `decoy library fsck` "
    "names it and `decoy library clean` removes it"
)
_STUCK_TEXT = (
    "an expired library scratch folder could not be removed and is kept until a later command "
    "or `decoy library clean` removes it"
)
_UNLISTED_TEXT = (
    "scratch/ cannot be listed, so no expired folder in it is removed; `decoy library fsck` "
    "checks the library"
)
_WARNED: set[Path] = set()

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


def _created(root: Path, path: Path) -> Path:
    """A new protected folder at `path`; one already there is refused and left as it is."""
    if kind_of(root, path) not in (None, "dir"):
        raise LibraryError(LIBRARY_PATH_UNSAFE)
    failure: BaseException | None = None
    try:
        return create_protected_dir(path, ledger=CleanupLedger())  # never removed by the ledger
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
    name = f"{owner}-{invocation_id}"
    if ttl is not None and not _KEPT_NAME.fullmatch(name):  # recovery must know it again
        raise ValueError("a kept folder is named by a producer and a UUID4")
    scratch = _scratch_root(library)
    sweep_expired(library)
    if ttl is not None:
        kept = ScratchAllocation(
            _created(library.root, scratch / name), kept=True, root=library.root,
            warnings=library.layout_warnings,
        )  # fmt: skip
        held: int | None = None
        try:
            stamp = (datetime.now(timezone.utc) + ttl).strftime(_STAMP)
            kept.write(EXPIRES_FILE, stamp.encode("ascii"))
            held, _busy = _claim(kept.path)
            if held is None and advisory_lock_available():
                raise LibraryError(LIBRARY_LOCK_UNAVAILABLE)  # never handed out unmarked
        except BaseException:
            delete_tree(library.root, kept.path)  # this call made it
            raise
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


def _claim(folder: Path) -> tuple[int | None, bool]:
    """Lock a kept folder's expiry file, which marks the folder as in use: (descriptor, busy).
    Busy means another process holds it. No descriptor and not busy means it cannot be locked."""
    if not advisory_lock_available():
        return None, False
    try:
        return lock_exclusive(folder / EXPIRES_FILE), False
    except PrivateFileError as exc:
        return None, exc.code == PRIVATE_BUSY


def _release(held: int | None) -> None:
    if held is not None:
        os.close(held)


def sweep_expired(library: Library, *, now: datetime | None = None) -> list[str]:
    """Remove the kept allocations that are past their time; return their names.

    Runs when a command opens scratch or stores a record, so a value-bearing allocation (a scan
    detail file) does not outlive its TTL. Only folders the library allocated are judged. One a
    running command holds stays. One sweep removes at most `SWEEP_LIMIT`; a folder that cannot
    be removed stays with its deadline, is warned about once, and does not count. No fault here
    fails the command that triggered the sweep. A folder whose expiry cannot be told is kept and
    warned about once (`decoy library clean`).
    """
    moment = now or datetime.now(timezone.utc)
    removed: list[str] = []
    found = _judged(library.root, moment)
    if found is None:
        _warn(library.root / SCRATCH, _UNLISTED_TEXT)
    for entry, state in found or []:
        if state == "unknown":
            _warn(entry.path, _KEPT_TEXT)
        if state != "expired" or len(removed) >= SWEEP_LIMIT:
            continue
        held, busy = _claim(entry.path)
        if busy:
            continue
        try:
            if _removed(library.root, entry.path, moment):
                removed.append(entry.name)
        finally:
            _release(held)
    return removed


def _removed(root: Path, folder: Path, now: datetime) -> bool:
    """Delete an expired folder; True only when it is gone. One that stays keeps a deadline that
    has passed, so a later command tries again."""
    with contextlib.suppress(LibraryError, OSError):
        delete_tree(root, folder)
    with contextlib.suppress(LibraryError, OSError):
        if kind_of(root, folder) is None:
            return True
        if read_capped(root, folder / EXPIRES_FILE, _MAX_STAMP_BYTES) is None:
            stamp = now.strftime(_STAMP).encode("ascii")
            replace_file(root, folder, EXPIRES_FILE, stamp, tmp_dir=folder)
    _warn(folder, _STUCK_TEXT)
    return False


def _judged(root: Path, now: datetime) -> list[tuple[Entry, str]] | None:
    """Each folder under `scratch/` with `expired`, `live`, `unknown` or `foreign`. Empty when
    there is no `scratch/`, None when it cannot be listed."""
    scratch = root / SCRATCH
    try:
        if kind_of(root, scratch) is None:
            return []
        found = entries(root, scratch) or []
    except (LibraryError, OSError):
        return None
    return [(e, _state(root, e, now)) for e in found if e.kind == "dir"]


def left_for_hand(root: Path) -> list[Path]:
    """What `library fsck` names for `library clean`: a folder whose expiry cannot be told, one
    with an expiry file and a name Decoy does not remove, and a `scratch/` that cannot be listed."""
    found = _judged(root, datetime.now(timezone.utc))
    if found is None:
        return [root / SCRATCH]
    return [e.path for e, state in found if state in {"unknown", "foreign"}]


def _state(root: Path, folder: Entry, now: datetime) -> str:
    """Ownership first, then the time. A folder the library does not remove by its name is left
    to `library clean`, and is `foreign` when it has an expiry file. The recorded time decides while it is readable and no further away than the
    longest time Decoy keeps a folder. Otherwise the folder is expired once nothing in it has
    changed for that long."""
    if not _KEPT_NAME.fullmatch(folder.name):
        with contextlib.suppress(LibraryError, OSError):
            if kind_of(root, folder.path / EXPIRES_FILE) is None:
                return "live"  # staging, or a folder of the user's
        return "foreign"
    stamp: datetime | None = None
    try:
        data = read_capped(root, folder.path / EXPIRES_FILE, _MAX_STAMP_BYTES)
        text = (data or b"").decode("ascii").strip()  # an editor's newline is not part of it
        stamp = datetime.strptime(text, _STAMP).replace(tzinfo=timezone.utc)
    except (LibraryError, OSError, ValueError):
        pass
    if stamp is not None and stamp <= now + KEPT_TTL:
        return "expired" if stamp <= now else "live"
    unreadable: list[Path] = []
    try:
        inside = walk_tree(root, folder.path, unreadable=unreadable)
    except (LibraryError, OSError):
        return "unknown"
    if unreadable:
        return "unknown"  # an age from part of a folder is no age
    changed = max([folder.mtime, *(e.mtime for e in inside)])
    return "expired" if changed <= (now - KEPT_TTL).timestamp() else "unknown"


def _warn(folder: Path, text: str) -> None:
    if folder not in _WARNED:  # one command may sweep twice
        _WARNED.add(folder)
        console = setup_output(json_=False, quiet=False, verbose=False).err_console
        console.print(warn("warning:"), text, markup=False)


def clean_preview(library: Library) -> list[Entry]:
    """Every entry of `scratch/`, judged without following it (`decoy library clean`).

    Empty when there is no `scratch/`; `library_path_unsafe` when `scratch/` is a link or not a
    folder; `library_lock_unavailable` for a degraded library, which `clean --yes` cannot lock.
    """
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
