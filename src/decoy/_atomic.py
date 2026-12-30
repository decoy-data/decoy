"""The one atomic file writer for the CLI.

The sequence is the standard durable replace: write a temp file on the same volume, fsync it,
move it onto the target, fsync the directory. Sources: SQLite's rollback-journal commit and the
ext4 documentation on rename and fsync; `os.replace` as the successor to the deprecated
`atomicwrites` package (https://github.com/untitaker/python-atomicwrites), whose
`atomic_write` context manager is the shape of `staged_local_target`; the engine's
`fileaccess.write_private` recipe, mirrored without its file-access policy so it runs on Windows.
Creation and every mode change live in `_private_file`, the one module Windows ACLs will change.
Local plan: `plan/local-record-library:docs/plans/2026-11-05-local-record-library.md` section 4.9.

Rules this module owns (tests/sentry/test_atomic_writer.py fails when `os.replace`,
`os.rename`, `os.link` or `tempfile.mkstemp` appear elsewhere in `src/decoy/` outside its
allowlist):

* After any failure the target holds the old bytes or the new bytes, never neither, and no
  temp file is left behind (a SIGKILL can still leave a hidden `.<name>.decoy-*.tmp`).
* An error carries a fixed code and an errno, never a path (an `OSError` text names the path),
  and its cause is not chained. `describe` renders it for the CLI.
* `write_atomic` (library-controlled names, such as record ids) checks the name against an
  allowlist portable on Windows and POSIX. `write_local_target` and the staged forms
  (a path the user chose and the caller already resolved) accept any single path component
  except `.`, `..`, an empty name, a separator, NUL or a Windows device name.
* `staged_local_target` and `staged_private_target` are the streaming forms for a writer that
  needs a path (pandas, pyarrow). They follow a symlink and write a FIFO, device or fd alias
  through. The first keeps the old file's mode bits; the second publishes 0600 (POSIX only: on
  Windows the file inherits its folder's permissions).
* Every write (`write_atomic`, `write_local_target`, both staged forms) runs through one core,
  `_staged`: create the temp, publish, clean up, sync.
* `CREATE_ONCE` never replaces a file. Where the mount offers no atomic no-clobber
  move, it fails with `atomic_noclobber_unsupported` instead of checking then replacing.

* `replace_symlink` is the one link swap: a temp link beside the target, then `os.replace`.
  It replaces only a symlink (or nothing), never a regular file or directory.

* `publish_local_targets` (several files of one folder as one unit) lives in `_atomic_batch`;
  it uses the staging, backup, publish and rollback steps of this module.

Not covered: the vault commit in `cli/run/_vault.py`, which needs a hard-link backup and rollback,
and the install-directory moves in `distribution/`. Both are allowlisted with reasons.
"""

from __future__ import annotations

import contextlib
import enum
import errno
import os
import re
import secrets
import shutil
import stat
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from decoy import _private_file
from decoy._private_file import (
    apply_mode,
    create_exclusive,
    restrict_owner_only,
)

__all__ = [
    "ATOMIC_BAD_NAME",
    "ATOMIC_BATCH_BUSY",
    "ATOMIC_BATCH_INVALID",
    "ATOMIC_LOCK_UNAVAILABLE",
    "ATOMIC_NOCLOBBER_UNSUPPORTED",
    "ATOMIC_ROLLBACK_INCOMPLETE",
    "ATOMIC_SYNC_FAILED",
    "ATOMIC_TARGET_BUSY",
    "ATOMIC_TARGET_EXISTS",
    "ATOMIC_WRITE_FAILED",
    "AtomicWriteError",
    "WriteMode",
    "backup_name",
    "describe",
    "destination_entry",
    "durable_copy",
    "fsync_directory",
    "is_device_name",
    "is_written_through",
    "replace_symlink",
    "staged_destination",
    "staged_local_target",
    "staged_private_target",
    "write_atomic",
    "write_local_target",
]

ATOMIC_WRITE_FAILED = "atomic_write_failed"
# The new bytes are in place but the directory entry may not be durable yet.
ATOMIC_SYNC_FAILED = "atomic_sync_failed"
ATOMIC_BAD_NAME = "atomic_name_invalid"
# Windows only: the target was still held open by another program after the bounded retry.
# The writer says so itself, so a caller never infers "busy" from errno and the platform.
ATOMIC_TARGET_BUSY = "atomic_target_busy"
# CREATE_ONCE on a mount with no atomic no-clobber move (no hard links).
ATOMIC_NOCLOBBER_UNSUPPORTED = "atomic_noclobber_unsupported"
# `_atomic_batch.publish_local_targets`: another publisher holds the folder; a create-only target exists;
# the batch is malformed (empty, two folders, a repeated name, a target that cannot be staged).
ATOMIC_BATCH_BUSY = "atomic_batch_busy"
ATOMIC_TARGET_EXISTS = "atomic_target_exists"
ATOMIC_BATCH_INVALID = "atomic_batch_invalid"
# `_atomic_batch.publish_local_targets` failed and could not undo every target; the error's `kept` holds
# the hidden backup names (each one the old bytes of a file that was not put back) and its
# `left` the names of new files that could not be removed.
ATOMIC_ROLLBACK_INCOMPLETE = "atomic_rollback_incomplete"
# `_atomic_batch.folder_lock(require_available=True)` on a host with no advisory lock.
ATOMIC_LOCK_UNAVAILABLE = "atomic_lock_unavailable"

# One allowlist for every OS, so a name that is safe here is safe on Windows too. Windows
# also treats a device stem (CON, NUL, ...) as the device with or without an extension.
_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
# The reserved set follows CPython's os.path.isreserved (Lib/ntpath.py, 3.13): COM0 and
# LPT0 are not devices, and the superscript forms are.
_DEVICE_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{c}" for c in "123456789\u00b9\u00b2\u00b3"}
    | {f"LPT{c}" for c in "123456789\u00b9\u00b2\u00b3"}
)

_sleep = time.sleep  # a module attribute so tests can replace it

# 10 attempts, 9 sleeps: 10 ms doubling, capped at 160 ms, 950 ms in total.
_RETRY_ATTEMPTS = 10
_RETRY_FIRST_SECONDS = 0.010
_RETRY_CAP_SECONDS = 0.160

# `os.link` refusals that mean "this mount has no hard links" (some FUSE and exFAT
# mounts), as opposed to a real fault such as EXDEV or ENOSPC.
_NO_HARD_LINKS = frozenset(
    code
    for code in (
        errno.EPERM,
        errno.ENOSYS,
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EOPNOTSUPP", None),
    )
    if code is not None
)


class WriteMode(enum.Enum):
    CREATE_ONCE = "create_once"  # never replace an existing target (records)
    REPLACE = "replace"  # replace the target in one step (refs, state, outputs)


class AtomicWriteError(Exception):
    """A failed atomic write. `code` is one of the ATOMIC_* constants; `errno` may be None.

    The text is the code alone. It never holds the directory, the name or the OS message.
    `kept` names (file names, no folder) the backups a failed rollback left on disk; `left`
    names the new files it could not remove.
    """

    def __init__(
        self,
        code: str,
        os_errno: int | None = None,
        kept: tuple[str, ...] = (),
        left: tuple[str, ...] = (),
    ) -> None:
        super().__init__(code)
        self.code = code
        self.errno = os_errno
        self.kept = kept
        self.left = left


def write_atomic(
    directory: Path,
    name: str,
    data: bytes,
    mode: WriteMode,
    *,
    tmp_dir: Path | None = None,
) -> bool:
    """Write `data` to `directory/name` atomically with owner-only permissions.

    `tmp_dir` holds the temp file and must be on the same volume as `directory`
    (default: `directory` itself). Returns True when this call put the bytes at the
    target. Returns False only for `CREATE_ONCE` when the target already existed; the
    caller then verifies the existing content (for a record, by its id) and treats a
    match as success. Raises `AtomicWriteError`.
    """
    _require_name(name)
    return _put_at(directory / name, data, mode, tmp_dir)


def write_local_target(path: Path, data: bytes, mode: WriteMode) -> bool:
    """Write `data` to `path`, a target the user chose and the caller already resolved.

    For `--output` style paths where `write_atomic`'s portable-name allowlist would reject
    names that always worked (spaces, a leading `_` or `.`, non-ASCII). The caller owns
    containment; this checks only that the last component is one safe path component.
    `REPLACE` follows a symlink like `staged_private_target`; `CREATE_ONCE` treats an
    existing symlink as existing. Same return value and errors as `write_atomic`.
    """
    _require_component(path.name)
    if mode is WriteMode.REPLACE:
        return _put(staged_private_target(path), lambda tmp: tmp.write_bytes(data))
    return _put_at(path, data, mode, None)


def durable_copy(source: Path, target: Path, mode: WriteMode) -> bool:
    """Copy the file `source` onto `target`, a new owner-only file, durably.

    The bytes go to a temporary name in the target's folder and are synced; then `REPLACE`
    moves it over the target (an earlier copy is replaced whole) and `CREATE_ONCE` publishes
    it with the no-clobber move, which fails closed with no check-then-act window. The folder
    is synced last. Never a link into `source`: the copy is a separate file. Returns True when
    this call put the bytes at the target, False only for `CREATE_ONCE` on an existing target.
    A source that cannot be read raises `AtomicWriteError` and leaves the old target and no
    temp; a failed folder sync raises after the new bytes are in place. One sequence for every caller, so the store copy and the copy back
    into a stage do not each re-derive it.
    """
    _require_component(target.name)
    outcome = _Outcome()
    stage = _staged(target, private=True, mode=mode, outcome=outcome)
    return _put(stage, lambda tmp: shutil.copyfile(source, tmp), outcome)


def describe(exc: AtomicWriteError) -> str:
    """The one renderer for a CLI message: the code, plus the OS reason when there is one."""
    if exc.errno:
        return f"{exc.code} ({os.strerror(exc.errno)})"
    return exc.code


_SPECIAL_KINDS = (stat.S_ISFIFO, stat.S_ISCHR, stat.S_ISBLK, stat.S_ISSOCK)
_OWNER_RW = 0o600
# The fd aliases, matched on the user-given path before any symlink is resolved. Not all of
# /dev or /proc: /dev/shm is a real tmpfs and must be staged.
_FD_ALIAS = re.compile(r"/dev/(?:stdin|stdout|stderr|fd/[0-9]+)|/proc/self/fd/[0-9]+")


def destination_entry(path: Path, *, follow_final: bool = False) -> Path:
    """Return the strictly resolved parent and the entry an output writer uses."""
    absolute = Path(path).absolute()
    parent = Path(os.path.realpath(absolute.parent, strict=True))
    entry = parent / absolute.name
    if not follow_final:
        return entry
    followed = Path(os.path.realpath(entry))
    followed_parent = Path(os.path.realpath(followed.parent, strict=True))
    return followed_parent / followed.name


def _final_bits(tmp: str, existing: os.stat_result | None, private: bool, created: int) -> int:
    """Mode for the published file: 0600 if private, else the old file's bits, else a new file's.

    A different group on the old file is copied with chown when allowed; when it is not, the
    old bits are cut to what a new file would have, so the replacement never grants more.
    """
    if private:
        return _OWNER_RW
    if existing is None or not stat.S_ISREG(existing.st_mode):
        return created
    copied = stat.S_IMODE(existing.st_mode) & 0o777
    if not _private_file._WINDOWS and existing.st_gid != os.stat(tmp).st_gid:
        try:
            os.chown(tmp, -1, existing.st_gid)
        except OSError:
            return copied & created
    return copied


def commit_gate() -> None:
    """Passed before anything is committed or published. The process entry sets it to refuse after
    a stop signal; a library caller commits freely."""


def _publish(tmp: str, real: Path, bits: int, mode: WriteMode) -> bool:
    """Fsync the data while still owner-only, apply the mode, and move the temp into place.
    Returns False only for `CREATE_ONCE` when the target already exists."""
    fd = os.open(tmp, os.O_RDWR)  # Windows FlushFileBuffers needs write access
    try:
        os.fsync(fd)  # takes long for a large file: the file is not widened until it is done
        apply_mode(fd, tmp, bits)
    finally:
        os.close(fd)
    if mode is WriteMode.CREATE_ONCE:
        return _create_once(tmp, real)
    _retry_on_windows(lambda: os.replace(tmp, real))
    return True


@dataclass
class _Outcome:
    created: bool = True


@contextlib.contextmanager
def _staged(
    real: Path,
    *,
    private: bool,
    mode: WriteMode = WriteMode.REPLACE,
    tmp_dir: Path | None = None,
    existing: os.stat_result | None = None,
    outcome: _Outcome | None = None,
) -> Iterator[Path]:
    """The one create, publish, clean-up and sync core behind every atomic write.

    Yields a temp path (owner-only while it is written). A clean exit publishes it onto `real`;
    any exception removes it and propagates unchanged. Setup and commit failures raise
    `AtomicWriteError` with no exception context.
    """
    tmp = ""
    created = 0
    failed = False
    failed_errno: int | None = None
    failed_code = ATOMIC_WRITE_FAILED
    try:
        # Owner-only while written: create_exclusive narrows the temp before returning it.
        tmp, created = create_exclusive(tmp_dir or real.parent, real.name, private=private)
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    alive = True  # the temp name still exists and must be removed on the way out
    made = False
    try:
        yield Path(tmp)
        commit_gate()
        try:
            made = _publish(tmp, real, _final_bits(tmp, existing, private, created), mode)
        except OSError as exc:
            failed, failed_errno = True, exc.errno
            if isinstance(exc, _TargetHeld):
                failed_code = ATOMIC_TARGET_BUSY
        else:
            alive = not made or (mode is WriteMode.CREATE_ONCE and not _private_file._WINDOWS)
            if made and alive:
                # The hard-link move leaves the temp name as a second link; drop it before the
                # directory sync so a crash cannot leave a stray hidden entry.
                try:
                    os.unlink(tmp)
                except OSError:
                    pass  # left for the cleanup below to retry
                else:
                    alive = (
                        False  # gone, so the cleanup cannot unlink a name another process reused
                    )
    finally:
        if alive:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    # Raised outside the except block so the OSError (its text names the path) is not kept as
    # `__context__`.
    if failed:
        raise AtomicWriteError(failed_code, failed_errno)
    if made:
        _sync_directories(real.parent, tmp_dir)
    if outcome is not None:
        outcome.created = made


def _put(
    stage: AbstractContextManager[Path],
    fill: Callable[[Path], object],
    outcome: _Outcome | None = None,
) -> bool:
    """Fill the temp that `stage` yields with `fill`, mapping an OS failure to the atomic code.

    The one error boundary for byte writes and file copies."""
    failed = False
    failed_errno: int | None = None
    try:
        with stage as tmp:
            fill(tmp)
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    return outcome.created if outcome is not None else True


def _put_at(real: Path, data: bytes, mode: WriteMode, tmp_dir: Path | None) -> bool:
    outcome = _Outcome()
    stage = _staged(real, private=True, mode=mode, tmp_dir=tmp_dir, outcome=outcome)
    return _put(stage, lambda tmp: tmp.write_bytes(data), outcome)


_STD_FDS = {"/dev/stdin": 0, "/dev/stdout": 1, "/dev/stderr": 2}


def _restrict_fd_target(alias: str) -> None:
    """Make a regular file behind an fd alias owner-only before private bytes reach it.

    `decoy unmask -o /dev/stdout > out.csv` writes through the shell's file, which the shell
    created with the umask default. A pipe or terminal keeps nothing, so only a regular file
    is narrowed. If the fd is closed, or the file cannot be made 0600, the write is refused.
    """
    fd = _STD_FDS[alias] if alias in _STD_FDS else int(alias.rsplit("/", 1)[1])
    failed_errno: int | None = None
    narrowed = True
    try:
        info = os.fstat(fd)
        if stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) & 0o077:
            restrict_owner_only(fd, alias)
    except OSError as exc:
        narrowed, failed_errno = False, exc.errno
    if not narrowed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)


def _refuse_foreign_symlink(path: Path) -> None:
    """Refuse a final-component symlink that another user owns.

    The write follows a symlink, so a local user could point one at a file of the victim's own
    and have the replacement land there (lost data, not a leak: the bytes are 0600). This
    mirrors Linux `fs.protected_symlinks`, which macOS lacks. A link the user owns is followed.
    """
    if _private_file._WINDOWS:
        return
    try:
        info = os.lstat(path)
    except OSError:
        return  # missing or unreadable: the stat that follows reports it
    if stat.S_ISLNK(info.st_mode) and info.st_uid != os.geteuid():
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, errno.EPERM)


@dataclass(frozen=True)
class _Destination:
    """What one output path is, by the one set of rules every writer shares.

    `through` is set for a target written as is, never staged: an fd alias (`alias`, POSIX) or
    a FIFO, device or socket. Otherwise `entry` is the real file a stage replaces and
    `existing` its stat (None when missing).
    """

    through: bool
    alias: str | None = None
    entry: Path | None = None
    existing: os.stat_result | None = None


def _classify(path: Path) -> _Destination:
    """The destination rules: one safe component, fd aliases, a foreign-owned final link,
    special files, then the strict resolve with the final link followed. Raises
    `AtomicWriteError`."""
    _require_component(path.name)
    failed = False
    failed_errno: int | None = None
    try:
        entry = destination_entry(path)
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    # Keep direct /proc/self and //dev aliases without text-collapsing a path that contains `..`.
    written = re.sub(r"^/+", "/", os.fspath(path.absolute()))
    resolved = re.sub(r"^/+", "/", os.fspath(entry))
    alias = written if _FD_ALIAS.fullmatch(written) else resolved
    if not _private_file._WINDOWS and _FD_ALIAS.fullmatch(alias):
        return _Destination(through=True, alias=alias)
    _refuse_foreign_symlink(path)
    existing: os.stat_result | None = None
    try:
        existing = os.stat(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    if existing is not None and any(kind(existing.st_mode) for kind in _SPECIAL_KINDS):
        return _Destination(through=True)  # before realpath: /dev/stdout resolves unopenable
    try:
        entry = destination_entry(path, follow_final=True)
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    return _Destination(through=False, entry=entry, existing=existing)


def staged_destination(path: Path) -> Path:
    """The real file a stage for `path` replaces, by the rules of `staged_local_target`.

    For a writer that stages first and publishes later (the fixed-folder batch). A target that
    is written through (an fd alias, a FIFO, device or socket) cannot be held back, so it is
    refused with `ATOMIC_BATCH_INVALID`, as is a foreign-owned final link (`EPERM`).
    """
    found = _classify(path)
    if found.through or found.entry is None:
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    return found.entry


def is_written_through(path: Path) -> bool:
    """Whether `path` is written as is and never staged (an fd alias, a FIFO, device or socket).
    Raises `AtomicWriteError` as `staged_destination` does."""
    return _classify(path).through


@contextlib.contextmanager
def _staged_target(path: Path, private: bool) -> Iterator[Path]:
    found = _classify(path)
    if found.alias is not None:
        if private:
            _restrict_fd_target(found.alias)
        yield path  # /dev/stdout, /dev/fd/N, /proc/self/fd/N: a redirect is written through
        return
    if found.through or found.entry is None:
        yield path  # a FIFO, device or socket is written through
        return
    with _staged(found.entry, private=private, existing=found.existing) as tmp:
        yield tmp


def staged_local_target(path: Path) -> AbstractContextManager[Path]:
    """Yield a temp path beside `path`; publish it onto `path` only if the block exits cleanly.

    The shape of `atomicwrites.atomic_write`. An exception from the block removes the temp and
    propagates unchanged, so `path` keeps its old bytes or stays missing. A symlink is followed
    and its destination replaced. A FIFO, device or socket, and an fd alias (/dev/stdout,
    /dev/fd/N, /proc/self/fd/N), is yielded as is, with no staging. The published file keeps an
    existing output's mode bits; a new one gets the umask default.
    """
    return _staged_target(path, False)


def staged_private_target(path: Path) -> AbstractContextManager[Path]:
    """`staged_local_target` for restored or sensitive data: the published file is 0600.

    An fd alias redirected to a regular file has that file narrowed to 0600 before the block
    runs, or the write is refused.

    On Windows the mode bits do not apply: the file inherits its folder's permissions.
    """
    return _staged_target(path, True)


def is_device_name(name: str) -> bool:
    """True when Windows treats `name` as a device (CON, NUL, COM1...), with or without extension."""
    return name.split(".", 1)[0].rstrip(" ").upper() in _DEVICE_STEMS


def _require_component(name: str) -> None:
    seps = {"/", os.sep, os.altsep or "/"}
    if (
        not name
        or name in {".", ".."}
        or "\0" in name
        or any(sep in name for sep in seps)
        or (_private_file._WINDOWS and (is_device_name(name) or "\\" in name or ":" in name))
    ):
        raise AtomicWriteError(ATOMIC_BAD_NAME)


def _require_name(name: str) -> None:
    if not (
        _NAME_PATTERN.fullmatch(name) is not None
        and not name.endswith(".")
        and not is_device_name(name)
        and PureWindowsPath(name).name == PurePosixPath(name).name == name
    ):
        raise AtomicWriteError(ATOMIC_BAD_NAME)


def _create_once(tmp: str, target: Path) -> bool:
    """Move `tmp` to `target` only if `target` does not exist; no check-then-act window."""
    no_hard_links: int | None = None
    try:
        if _private_file._WINDOWS:
            # os.rename fails on Windows when the target exists, which is the no-clobber move.
            _retry_on_windows(lambda: os.rename(tmp, target))
        else:
            os.link(tmp, target)
    except FileExistsError:
        return False
    except OSError as exc:
        if _private_file._WINDOWS or exc.errno not in _NO_HARD_LINKS:
            raise
        no_hard_links = exc.errno
    else:
        return True
    # No hard links on this mount and no other atomic no-clobber primitive: refuse. The
    # raise sits outside the except block so no OSError is chained.
    raise AtomicWriteError(ATOMIC_NOCLOBBER_UNSUPPORTED, no_hard_links)


class _TargetHeld(PermissionError):
    """The Windows retry ran out with the target still held open (`ATOMIC_TARGET_BUSY`)."""


# ERROR_SHARING_VIOLATION and ERROR_LOCK_VIOLATION: another handle holds the file, which clears.
# Access denied (5) or a folder in the way (267) is permanent and must not read as "try again".
_HELD_WINERRORS = frozenset({32, 33})


def _retry_on_windows(move: Callable[[], None]) -> None:
    """Run `move`, retrying on Windows only while the target is held open by another handle.

    Off Windows, or for any other refusal, the error propagates at once. On Windows, still held
    after the last try, it becomes `_TargetHeld` so the writer can report `ATOMIC_TARGET_BUSY`.
    """
    delay = _RETRY_FIRST_SECONDS
    held_errno: int | None = None
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            move()
            return
        except PermissionError as exc:
            if not _private_file._WINDOWS or getattr(exc, "winerror", None) not in _HELD_WINERRORS:
                raise
            held_errno = exc.errno
            if attempt == _RETRY_ATTEMPTS - 1:
                break
        _sleep(delay)
        delay = min(delay * 2, _RETRY_CAP_SECONDS)
    # Raised after the loop so the OSError (its text names the path) is not chained.
    raise _TargetHeld(held_errno, "target held open")


def replace_symlink(link: Path, target: str) -> None:
    """Point `link` at `target` (stored as given, so pass a relative one) in one step.

    A symlink cannot be retargeted in place, so the new link is made under a temporary name
    in the same folder and `os.replace`d over the old one: a reader sees the old target or
    the new one, never a missing link. Only a symlink (or nothing) is replaced; a regular
    file or folder in the way is refused so a pointer swap cannot clobber user data. Raises
    `AtomicWriteError` (no path, no cause) and leaves no temp link behind.
    """
    failed = False
    failed_errno: int | None = None
    try:
        if not stat.S_ISLNK(os.lstat(link).st_mode):
            failed = True
    except FileNotFoundError:
        pass
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    # Raised outside the except blocks so an OSError (its text names the path) is not kept as
    # `__context__`.
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)
    tmp = link.with_name(f".{link.name}.decoy-{secrets.token_hex(6)}.tmp")
    try:
        os.symlink(target, tmp)
        _retry_on_windows(lambda: os.replace(tmp, link))
    except OSError as exc:
        failed, failed_errno = True, exc.errno
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    if failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed_errno)


def restore_file(backup: str | Path, destination: Path) -> None:
    """Move `backup` back over `destination`: the one inline replace a batch rollback needs."""
    os.replace(backup, destination)


def fsync_directory(directory: Path) -> None:
    """Make a rename or unlink in `directory` durable. Raises plain `OSError`.

    Windows cannot open a directory and NTFS journals the rename, so it does nothing there.
    """
    if _private_file._WINDOWS:
        return
    fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sync_directories(directory: Path, tmp_dir: Path | None) -> None:
    """Sync the target directory, and the temp directory when it is a different one."""
    targets = [directory] if tmp_dir is None or tmp_dir == directory else [directory, tmp_dir]
    failed_errno: int | None = None
    failed = False
    try:
        for each in targets:
            fsync_directory(each)
    except OSError as exc:
        failed, failed_errno = True, exc.errno
    if failed:
        raise AtomicWriteError(ATOMIC_SYNC_FAILED, failed_errno)


def _stage_bytes(real: Path, data: bytes, private: bool, staged: list[tuple[str, int]]) -> None:
    """Write `data` to a fsynced temp beside `real`, listed in `staged` with the create-time bits
    before the first write: the batch removes what is listed, however the write ends."""
    staged.append(create_exclusive(real.parent, real.name, private=private))
    with open(staged[-1][0], "r+b") as handle:  # r+ so Windows FlushFileBuffers has write access
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _same_file(first: str | Path, second: Path) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


# Test-only fault hook, `None` in production: a test sets it to a callable that receives the
# point name, the target and the backup name, and may raise there.
_fault: Callable[[str, Path, str | None], None] | None = None


def _fault_point(point: str, real: Path, backup: str | None) -> None:
    if _fault is not None:
        _fault(point, real, backup)


class _Stage(enum.IntEnum):
    """Ledger states of one batch target. A transition only moves forward."""

    PROPOSED = 0  # a backup name is chosen; no link made, so the name is not owned
    LINKED = 1  # `os.link` returned: the batch owns the backup name (or none is needed)
    REPLACED = 2  # the replace has begun or finished
    RESTORED = 3  # the old file is back (or the new target is removed)
    SETTLED = 4  # cleanup decided the backup's fate


@dataclass
class _Entry:
    """One target in the batch ledger, kept in target order."""

    real: Path
    backup: str | None = None
    stage: _Stage = _Stage.PROPOSED


def _rollback(entries: Sequence[_Entry]) -> tuple[list[str], list[str]]:
    """Undo replaced targets, newest first: put the old file back, or remove a new one.

    Returns the backups it could not restore (cleanup keeps those on disk) and the file names
    of new targets it could not remove. A target whose replace never ran is fine: its new file
    is absent, or its backup is the file itself. A target is marked `RESTORED` only after the
    undo happened; cleanup re-checks identity itself and never trusts this walk to finish.
    """
    stuck: list[str] = []
    left: list[str] = []
    for entry in reversed(entries):
        if entry.stage is not _Stage.REPLACED:
            continue
        real, backup = entry.real, entry.backup
        try:
            if backup is None:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(real)
            else:
                same = _same_file(backup, real)
                _fault_point("rollback_samefile_checked", real, backup)
                if not same:  # else the replace never ran
                    _fault_point("rollback_before_restore", real, backup)
                    restore_file(backup, real)
            entry.stage = _Stage.RESTORED
        except OSError:
            if backup is None:
                left.append(real.name)
            else:
                stuck.append(backup)
    return stuck, left


def backup_name(real: Path, token: str | None = None) -> str:
    """The hidden backup name beside `real` (a fresh token unless given), cut to fit the folder.

    The one backup naming rule: the batch writes it and the journal reader rebuilds it from the
    token to check a name. The caller records it before `_backup`.
    """
    token = secrets.token_hex(6) if token is None else token
    return str(
        real.parent / _private_file.fit_name(real.parent, ".", real.name, f".decoy-{token}.bak")
    )


def _backup(real: Path, name: str) -> None:
    """Hard-link `name` to the file about to be replaced."""
    _fault_point("backup_link_before", real, name)
    os.link(real, name)
