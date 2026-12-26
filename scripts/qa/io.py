"""The one QA writer: private, create-once, atomic file publication.

Every file the QA tooling writes goes through this module, so a tester record or a corpus item is
never half written, never world readable and never silently replaced. A sentry
(`tests/unit/qa/test_io_sentry.py`) rejects any other open-for-write in `scripts/qa`.

Why a hard link: `os.replace` alone overwrites an existing target. The finished, fsynced
temporary file is linked to the target instead, which is atomic and fails if the target exists,
so two writers racing on one id cannot both win and a killed writer never leaves an empty target.
An interruption at any point removes the temporary file, so a retry with the same id works.

Standard library only, and no private product module (`decoy._*`). Plan section 4 chose this small
helper on purpose: the product's own atomic writers are private, and making them public would
widen the frozen surface, so QA keeps its own copy of the few primitives it needs.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path

PRIVATE_FILE = 0o600
PRIVATE_DIR = 0o700
PRIVATE_EXEC = 0o700  # a launcher-owned script, runnable by this user only
MAX_TREE_BYTES = 64 * 1024 * 1024  # the most `copy_private_tree` copies unless told otherwise
COPY_CHUNK = 1024 * 1024


class AlreadyPublished(FileExistsError):
    """The target exists. The message names the path only, never any content."""


class StagedFile:
    """A private temporary file next to its target, published at most once.

    The temporary file lives in the target's folder so the hard link stays on one filesystem and
    is atomic. Nothing appears at the target until `publish`.
    """

    def __init__(self, target: Path, fd: int, temp: Path) -> None:
        self.target = target
        self.path = temp
        self._fd: int | None = fd
        self._published = False

    def write(self, data: bytes) -> None:
        if self._fd is None:
            raise ValueError("the staged file is closed")
        view = memoryview(data)
        while view:
            view = view[os.write(self._fd, view) :]

    def close(self) -> None:
        if self._fd is not None:
            os.fsync(self._fd)
            os.close(self._fd)
            self._fd = None

    def publish(self) -> None:
        """Link the finished file to the target, then drop the temporary name.

        `os.link` is atomic and refuses an existing target, so the target either does not exist
        or is complete: there is no empty reservation for a killed process to leave behind. A
        kill after the link leaves the finished target plus a stray `.part` name, which is
        harmless.
        """
        self.close()
        if self._published:
            raise ValueError("the staged file was already published")
        exists = False
        try:
            os.link(self.path, self.target)
        except FileExistsError:
            exists = True
        if exists:  # raised outside the handler so the error carries no __context__
            raise AlreadyPublished(f"already exists: {self.target}")
        self._published = True
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path)
        _fsync_dir(self.target.parent)

    def discard(self) -> None:
        self.close()
        if not self._published:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.path)


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _ensure_parents(directory: Path) -> None:
    """Create each missing level as a private folder; refuse a symlinked parent."""
    missing = []
    probe = directory
    while not probe.exists() and not probe.is_symlink():
        missing.append(probe)
        probe = probe.parent
    # `probe` is the nearest level that exists. A symlink there could point anywhere.
    if probe.is_symlink() or not probe.is_dir():
        raise NotADirectoryError(f"refused: {probe} is not a real folder")
    for level in reversed(missing):
        make_private_dir(level)


def is_staging_name(name: str, target_name: str) -> bool:
    """True for the temporary name `staged_private` gives a file that will be `target_name`."""
    return name.startswith(f".{target_name}.") and name.endswith(".part")


@contextlib.contextmanager
def staged_private(target: Path, mode: int = PRIVATE_FILE) -> Iterator[StagedFile]:
    """Yield a `StagedFile` for `target`; remove the temporary file unless it was published."""
    target = Path(target)
    _ensure_parents(target.parent)
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".part", dir=target.parent)
    os.fchmod(fd, mode)
    staged = StagedFile(target, fd, Path(name))
    try:
        yield staged
    finally:
        staged.discard()


def publish_private_once(target: Path, data: bytes, mode: int = PRIVATE_FILE) -> None:
    """Write `data` to `target` as a private file that did not exist before, atomically."""
    with staged_private(target, mode) as staged:
        staged.write(data)
        staged.publish()


def publish_private_dir(target: Path, files: Mapping[str, bytes]) -> None:
    """Create the folder `target` holding `files`, all at once; an existing target is refused.

    The files are written into a private folder beside `target`, which is then renamed into
    place, so a reader sees every file or no folder. A rename would replace an empty folder, so
    the target is checked first; a non-empty one also makes the rename itself fail.
    """
    target = Path(target)
    if any(Path(name).name != name for name in files):
        raise ValueError("refused: a file name must not hold a folder")
    _ensure_parents(target.parent)
    if os.path.lexists(target):
        raise AlreadyPublished(f"already exists: {target}")
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", suffix=".part", dir=target.parent))
    try:
        for name, data in files.items():
            publish_private_once(staging / name, data)
        taken = False
        try:
            os.rename(staging, target)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY, errno.ENOTDIR):
                raise
            taken = True
        if taken:  # raised outside the handler so the error carries no __context__
            raise AlreadyPublished(f"already exists: {target}")
        _fsync_dir(target.parent)
    finally:
        discard_tree(staging)  # a no-op after the rename


def publish_or_same(target: Path, data: bytes) -> bool:
    """Publish once, or accept an existing target that already holds exactly `data`.

    True when this call wrote the file, False when an identical file was already there. That makes
    a retry after an interruption safe, while a different file at the target is still refused. The
    existing file is read without following a symlink.
    """
    lost = False
    try:
        publish_private_once(target, data)
    except AlreadyPublished:
        lost = True
    if not lost:
        return True
    if not _holds(target, data):
        raise AlreadyPublished(f"already exists with other content: {target}")
    return False


def _holds(target: Path, data: bytes) -> bool:
    """True when `target` is our own private regular file holding exactly `data`.

    `O_NONBLOCK` keeps a FIFO from hanging the open, and the fstat then refuses it, a directory, a
    file owned by someone else and a file others can read or write.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(target, flags)
    except OSError:
        return False
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(fd)
        return False
    with os.fdopen(fd, "rb") as handle:
        return handle.read() == data


@contextlib.contextmanager
def exclusive_claim(key: Path, *, wait: bool = True) -> Iterator[None]:
    """Hold an exclusive claim on `key` (usually a target path) while the body runs.

    With `wait=False` a claim someone else holds raises `BlockingIOError` at once instead of
    waiting, for the node-wide pass lock and for recovery, which skips a tester still running.

    It is an advisory `flock` on a private `.<name>.lock` file next to `key`. The kernel drops the
    claim when the process dies, so a killed writer leaves no stale reservation to clean up. A
    second claimer waits, then runs after the first finishes and can see what it published. The lock
    file is removed on release, and the claimer re-checks that the file it locked is still the one
    on disk, so removal cannot let two holders in.
    """
    key = Path(key)
    _ensure_parents(key.parent)
    lock = key.parent / f".{key.name}.lock"
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    while True:
        fd = os.open(lock, flags, PRIVATE_FILE)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError(f"refused: {lock} is not our private lock file")
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            try:
                current = os.stat(lock).st_ino
            except FileNotFoundError:
                current = None  # the last holder removed it while we waited: take the new one
            if current == info.st_ino:
                break
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(lock)
        os.close(fd)


def open_read_nofollow(path: Path) -> int:
    """Open `path` read-only and return its fd; a symlink at the path is refused.

    The caller `fstat`s the fd, so a check made on the path earlier can be compared with what was
    really opened. The fd is close-on-exec and non-blocking, so a FIFO planted at the path opens
    at once and the caller's `fstat` then refuses it, instead of the open waiting for a writer.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
    return os.open(path, flags)


def append_private_line(path: Path, line: str) -> None:
    """Append one line to a private file, creating it 0600; a symlink is refused.

    The generated repro shim calls this to record its witness, so the shim has no file writer of
    its own. `O_APPEND` keeps concurrent lines whole.
    """
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags, PRIVATE_FILE)
    try:
        view = memoryview((line + "\n").encode("utf-8"))
        while view:
            view = view[os.write(fd, view) :]
    finally:
        os.close(fd)


def copy_private_tree(source: Path, dest: Path, *, unbounded: bool = False) -> None:
    """Copy the regular files under `source` into a new private tree at `dest`.

    A symlink or special file is refused (it could point outside the folder), the owner exec bit
    is kept so a repro script still runs, and the total size is capped at `MAX_TREE_BYTES` (unless
    `unbounded`, for a tree whose size the caller verifies another way, such as a corpus item). Files are copied in chunks, so a large file is never held whole in memory.
    """
    source, dest = Path(source), Path(dest)
    _ensure_parents(dest)
    total = 0
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"refused: {relative} is a symlink or special file")
        if path.is_dir():
            _ensure_parents(dest / relative)
            continue
        info = path.stat()
        total += info.st_size
        if not unbounded and total > MAX_TREE_BYTES:
            raise ValueError("refused: the folder is over the size cap")
        mode = PRIVATE_EXEC if info.st_mode & stat.S_IXUSR else PRIVATE_FILE
        with staged_private(dest / relative, mode) as staged, path.open("rb") as handle:
            while chunk := handle.read(COPY_CHUNK):
                staged.write(chunk)
            staged.publish()


@contextlib.contextmanager
def private_scratch_dir() -> Iterator[Path]:
    """A 0700 temporary folder for tools that must write a file themselves (a DuckDB database)."""
    with tempfile.TemporaryDirectory(prefix="qa-scratch-") as name:
        os.chmod(name, PRIVATE_DIR)
        yield Path(name)


def make_private_dir(path: Path, mode: int = PRIVATE_DIR) -> None:
    """Create one directory level with exactly `mode`; the parent must already exist.

    A path that exists is accepted only when it is a real directory (not a symlink) owned by this
    user with exactly `mode`; anything else is refused, so a pre-planted folder cannot be reused.
    """
    path = Path(path)
    exists = False
    try:
        os.mkdir(path, mode)
    except FileExistsError:
        exists = True
    if not exists:
        os.chmod(path, mode)  # mkdir applies the umask; the caller asked for exact bits
        return
    info = os.lstat(path)
    same = (
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == mode
    )
    if not same:
        raise FileExistsError(f"refused: {path} exists with another type, owner or mode")


def new_private_dir(path: Path, mode: int = PRIVATE_DIR) -> None:
    """Create one directory level with exactly `mode`; a path that exists is `FileExistsError`.

    The exclusive form of `make_private_dir`: two launchers racing for a session folder cannot
    both get it.
    """
    os.mkdir(path, mode)
    os.chmod(path, mode)  # mkdir applies the umask; the caller asked for exact bits


def open_private_capture(path: Path, *, inheritable: bool = False) -> int:
    """Create `path` once as a 0600 append-only file and return its fd (a symlink is refused).

    The fd is close-on-exec unless `inheritable` is set, for a launcher that hands it to a child.
    """
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_APPEND
    flags |= getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags, PRIVATE_FILE)
    try:
        os.fchmod(fd, PRIVATE_FILE)  # the umask can strip the bits `os.open` asked for
        if stat.S_IMODE(os.fstat(fd).st_mode) != PRIVATE_FILE:
            raise PermissionError(f"refused: {path} is not mode 0600")
        os.set_inheritable(fd, inheritable)
    except BaseException:
        os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        raise
    return fd


def discard_tree(path: Path) -> None:
    """Remove a folder this process just made, after a failed step, so no partial pass is left.

    Errors are ignored: it runs on a failure path, and a leftover is found by the next `init`,
    which refuses an existing pass folder.
    """
    shutil.rmtree(path, ignore_errors=True)
