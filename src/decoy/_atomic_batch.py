"""The one-folder batch publish, split out of `_atomic` to keep that file under its size cap.

`publish_local_targets` publishes a few files of one folder as one rollback unit; the rules
are in `_atomic`'s docstring. This module depends on `_atomic` and `_atomic` never imports it.
Four steps that move or link a file (`_stage_bytes`, `_backup`, `_publish`, `_rollback`) stay
in `_atomic`, the one choke point for them, and are read off that module at call time, so a
test that patches `_atomic._publish` still reaches the batch. This module holds the folder
locks and the order of the steps.

Each target is resolved once into a `BatchEntry` (absolute destination, stage, backup, final
mode, and the identity of the files the batch made and replaced). The locks, the publish, the
journal and the recovery read that one record, and the stage and backup names are made and
checked here alone (`create_stage`, `is_stage_for`, `is_backup_for`), so a journal reader cannot
disagree with the writer about where a file is. `undo` is the only code that changes files for a
journal, and it acts on a file only when its identity is in the record.
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import secrets
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ParamSpec, Protocol

from decoy import _atomic, _private_file
from decoy._atomic import (
    ATOMIC_BATCH_BUSY,
    ATOMIC_BATCH_INVALID,
    ATOMIC_LOCK_UNAVAILABLE,
    ATOMIC_ROLLBACK_INCOMPLETE,
    ATOMIC_TARGET_BUSY,
    ATOMIC_TARGET_EXISTS,
    ATOMIC_WRITE_FAILED,
    AtomicWriteError,
    WriteMode,
    _final_bits,
    _require_component,
    _sync_directories,
    _TargetHeld,
    destination_entry,
)
from decoy._private_file import (
    PRIVATE_BUSY,
    PRIVATE_OPEN_FAILED,
    PrivateFileError,
    create_private_exclusive,
    try_lock_exclusive,
)

__all__ = [
    "BatchEntry",
    "BatchJournal",
    "BatchOutcome",
    "FileId",
    "LocalTarget",
    "StagedTarget",
    "create_stage",
    "file_id",
    "folder_lock",
    "folder_lock_available",
    "folder_locks",
    "is_backup_for",
    "is_stage_for",
    "publish_local_targets",
    "publish_staged",
    "sync_folders",
    "undo",
]

_STAGE_PREFIX = ".decoy-stage-"  # the name keeps its suffix, so a writer still sees `.gz`
_STAGE_TOKEN = re.compile(r"\.decoy-stage-([0-9a-f]{12})\.")
_BACKUP_TOKEN = re.compile(r".*\.decoy-([0-9a-f]{12})\.bak", re.DOTALL)  # a name may hold a newline


@dataclass(frozen=True)
class LocalTarget:
    """One file of a `publish_local_targets` batch. `private` publishes it 0600."""

    path: Path
    data: bytes
    mode: WriteMode = WriteMode.REPLACE
    private: bool = False


@dataclass(frozen=True)
class StagedTarget:
    """One finished file of a `publish_staged` batch: `staged` moves onto `path`.

    `path` is the real destination (`staged_destination`), `staged` the owner-only file
    `create_stage` made beside it and `created` the bits that create would have given a new file.
    """

    path: Path
    staged: Path
    created: int
    mode: WriteMode = WriteMode.REPLACE
    private: bool = False  # published 0600, never the wider bits of the file it replaces


@dataclass(frozen=True)
class FileId:
    """What one lstat says about a file: enough to tell the file a batch made from any other
    file that later gets the same name (or the same inode number)."""

    dev: int
    ino: int
    size: int
    mtime_ns: int


def file_id(path: str | Path) -> FileId:
    """The identity of the file at `path`, links not followed. Raises plain `OSError`."""
    info = os.lstat(path)
    return FileId(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


@dataclass(frozen=True)
class BatchEntry:
    """One target of a batch, resolved once under the lock: the record the lock, the publish,
    the journal and the recovery all read. Every path is absolute; `stage` and `backup` sit
    beside `destination`; `backup` is None for a destination that did not exist; `bits` is the
    mode the published file gets. `new` is the stage as it will be published and `old` the
    device and inode of the replaced file (None for a new file): the proof `undo` needs."""

    destination: Path
    stage: Path
    backup: Path | None
    bits: int
    new: FileId
    old: tuple[int, int] | None


@dataclass
class BatchOutcome:
    """What a batch did, readable after any exit, an interrupt included: `committed` turns
    true at the commit point and `cleanup_failed` when a backup or folder sync after it
    failed (the new files are in place)."""

    committed: bool = False
    cleanup_failed: bool = False


class BatchJournal(Protocol):
    """The rollback journal of one batch, kept by the caller in `folder`. Every call runs
    under the lock.

    `recover` undoes a crashed batch, taking each folder its entries name through `hold`;
    `begin` makes the entries durable (file, then every folder they touch) before the first
    replace, or refuses them before anything changed; `retire` is the one removal: it syncs
    every folder of the entries, unlinks the journal and syncs its folder. A fault before the
    unlink leaves the journal; a fault in the last sync raises `ATOMIC_SYNC_FAILED`, the journal
    is already gone. `retired` turns true the moment the file is gone, so an interrupt in that
    last sync is still seen as a commit; `recover` leaves it false.
    """

    folder: Path
    retired: bool

    def recover(self, hold: Callable[[Path], None]) -> None: ...
    def begin(self, entries: Sequence[BatchEntry]) -> None: ...
    def retire(self) -> None: ...


def _stage_name(destination: Path, token: str) -> str:
    return _private_file.fit_name(
        destination.parent, f"{_STAGE_PREFIX}{token}.", destination.name, "", keep_end=True
    )


def create_stage(destination: Path) -> tuple[Path, int]:
    """Create the owner-only stage a writer fills for `destination`, beside it.

    Returns the stage and the bits a new file would get from the umask, which the publish
    applies to a destination that did not exist. The stage stays 0600 until then, so no other
    user reads the bytes early. Raises plain `OSError`.
    """
    tmp, created = _private_file.create_exclusive(
        destination.parent,
        destination.name,
        private=False,
        name=lambda: _stage_name(destination, secrets.token_hex(6)),
    )
    return Path(tmp), created


def is_stage_for(destination: Path, stage: Path) -> bool:
    """Whether `stage` is a name `create_stage` gives `destination` (rebuilt from its token)."""
    found = _STAGE_TOKEN.match(stage.name)
    return (
        found is not None
        and stage.parent == destination.parent
        and stage.name == _stage_name(destination, found[1])
    )


def is_backup_for(destination: Path, backup: Path) -> bool:
    """Whether `backup` is a name the batch gives the backup of `destination`."""
    found = _BACKUP_TOKEN.fullmatch(backup.name)
    return found is not None and str(backup) == _atomic.backup_name(destination, found[1])


def _unlink_quietly(path: str | Path) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path)


def _claim_path(directory: Path, claim_dir: Path) -> Path:
    """The claim file of one folder on a host with no advisory lock.

    It lives in `claim_dir`, Decoy's own state (never the output folder), and is keyed by the
    folder's file-system identity, so two spellings of one folder share one claim.
    """
    info = directory.stat()
    return claim_dir / f"{info.st_dev:x}-{info.st_ino:x}.claim"


@contextlib.contextmanager
def _external_claim(directory: Path, claim_dir: Path | None) -> Iterator[None]:
    """Exclusive claim by creating the claim file with `O_EXCL`: an existing file means busy.

    Only the claimant removes it. A crash leaves a stale claim that an operator removes once
    every publisher has stopped; nothing is ever read from the output folder to decide that.
    """
    failure: tuple[str, int | None] | None = None
    claim = None
    try:
        if claim_dir is None:
            raise OSError(errno.ENOLCK, "no lock folder")  # a host with no lock needs one
        claim = _claim_path(directory, claim_dir)
        locks = claim_dir
        here = directory.resolve()
        if locks.resolve() in (here, *here.parents):
            failure = (ATOMIC_BATCH_INVALID, None)  # publishing into the lock directory
        else:
            locks.mkdir(parents=True, exist_ok=True)
            if not create_private_exclusive(claim):
                failure = (ATOMIC_BATCH_BUSY if claim.exists() else ATOMIC_WRITE_FAILED, None)
    except OSError as exc:
        failure = (ATOMIC_WRITE_FAILED, exc.errno)
    if failure is not None:
        raise AtomicWriteError(*failure)
    try:
        yield
    finally:
        _unlink_quietly(claim)  # type: ignore[arg-type]


def folder_lock_available() -> bool:
    """Whether `folder_lock` is a real lock here: the one answer, read from `_private_file`."""
    return _private_file.advisory_lock_available()


@contextlib.contextmanager
def folder_lock(
    directory: Path, claim_dir: Path | None = None, *, require_available: bool = False
) -> Iterator[None]:
    """Hold a non-blocking exclusive lock on the folder itself, so no loose lock file exists.

    A second holder fails at once with `ATOMIC_BATCH_BUSY`; the lock never waits. Without
    `fcntl` (Windows) the exclusive claim is a file in Decoy's own state instead. A caller
    that cannot accept a claim file (the resume store) passes `require_available=True` and
    gets `ATOMIC_LOCK_UNAVAILABLE` there, never an unlocked block.
    """
    if not folder_lock_available():
        if require_available:
            raise AtomicWriteError(ATOMIC_LOCK_UNAVAILABLE)
        with _external_claim(directory, claim_dir):
            yield
        return
    failure: PrivateFileError | None = None
    fd = -1
    try:
        fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try_lock_exclusive(fd)
    except PrivateFileError as exc:
        failure = exc
    except OSError as exc:
        failure = PrivateFileError(PRIVATE_OPEN_FAILED, exc.errno)
    if failure is not None:
        if fd >= 0:
            os.close(fd)
        raise AtomicWriteError(
            ATOMIC_BATCH_BUSY if failure.code == PRIVATE_BUSY else ATOMIC_WRITE_FAILED,
            failure.errno,
        )
    try:
        yield
    finally:
        os.close(fd)  # closing releases the lock


@contextlib.contextmanager
def folder_locks(claim_dir: Path | None = None) -> Iterator[Callable[[Path], None]]:
    """Hold the locks of one batch: `hold(folder)` locks a folder once per identity.

    Every folder a batch or its recovery writes in is held, the journal's folder and every
    destination's parent, until the block ends. Raises `AtomicWriteError` as `folder_lock`.
    """
    held: set[tuple[int, int]] = set()
    with contextlib.ExitStack() as stack:

        def hold(directory: Path) -> None:
            failed: int | None = None
            try:
                info = directory.stat()
            except OSError as exc:
                failed = exc.errno or -1
            if failed is not None:
                raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
            if (info.st_dev, info.st_ino) not in held:
                stack.enter_context(folder_lock(directory, claim_dir))
                held.add((info.st_dev, info.st_ino))

        yield hold


def _matches(info: os.stat_result | None, ident: FileId) -> bool:
    return info is not None and (
        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        == (ident.dev, ident.ino, ident.size, ident.mtime_ns)
    )


def _lstat(path: Path) -> os.stat_result | None:
    """The lstat of `path`, None when absent. Any other fault is `OSError` (unprovable)."""
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _undo_state(entry: BatchEntry) -> bool | None:
    """Pass 1 for one entry, reads only. True: the batch replaced it. False: still untouched.
    None: its file is not provably the batch's, so nothing may be changed."""
    try:
        here = _lstat(entry.destination)
        if _matches(here, entry.new):
            if entry.old is None:
                return True
            held = None if entry.backup is None else _lstat(entry.backup)
            if held is not None and (held.st_dev, held.st_ino) == entry.old:
                return True
            return None
        if entry.old is None:
            return False if here is None else None
        if here is not None and (here.st_dev, here.st_ino) == entry.old:
            return False
    except OSError:
        return None
    return None


def _drop(path: Path | None, ident: tuple[int, int]) -> None:
    """Remove `path` only when its inode is the one the batch made (the name token is checked
    by the journal reader). A missing file is done."""
    if path is None:
        return
    here = _lstat(path)
    if here is not None and (here.st_dev, here.st_ino) == ident:
        path.unlink()


def undo(entries: Sequence[BatchEntry]) -> bool:
    """Undo a crashed batch from its journal, the only code that changes files for one.

    Pass 1 reads only and puts each entry in a state: replaced (the destination is the file
    the batch made, and its backup is the file it replaced), untouched (the destination is
    still the old file, or absent for a new one) or unknown. If any entry is unknown nothing
    is changed and False is returned. Pass 2, newest first, restores the backup (or removes
    the new file), then removes the stage and the backup when each is the inode the batch
    made. It can run again after a stop at any point. Entries it could not undo raise
    `ATOMIC_ROLLBACK_INCOMPLETE` after the rest were tried.
    """
    states = [(entry, _undo_state(entry)) for entry in entries]
    if any(state is None for _entry, state in states):
        return False
    stuck: list[str] = []
    left: list[str] = []
    for entry, replaced in reversed(states):
        try:
            if replaced and entry.old is None:
                entry.destination.unlink()
            elif replaced and entry.backup is not None:
                _atomic.restore_file(entry.backup, entry.destination)
            _drop(entry.stage, (entry.new.dev, entry.new.ino))
            if entry.old is not None:
                _drop(entry.backup, entry.old)
        except OSError:
            if entry.old is None:
                left.append(entry.destination.name)
            else:
                stuck.append(entry.backup.name if entry.backup is not None else "")
    if stuck or left:
        raise AtomicWriteError(ATOMIC_ROLLBACK_INCOMPLETE, kept=tuple(stuck), left=tuple(left))
    return True


def publish_local_targets(
    targets: Sequence[LocalTarget],
    *,
    check: Callable[[list[Path]], None] | None = None,
    claim_dir: Path | None = None,
) -> None:
    """Publish every target in order, or none: on any failure the old files come back.

    All targets sit in one folder, which this holds locked until it is done. Every file is
    staged and fsynced before the first replace. A file that already exists keeps a hard-link
    backup (the old inode, so its bytes and mode return exactly). If a replace fails, the
    published files are restored or removed and `AtomicWriteError` is raised; so are they on
    any other exception, `KeyboardInterrupt` included, which then propagates. A restore that
    fails keeps its backup and raises `ATOMIC_ROLLBACK_INCOMPLETE` instead, as does a backup
    that cannot be removed after the publish. A `CREATE_ONCE` target that exists once the lock
    is held is refused before anything changes. Lock, backup or staging failures also refuse
    before the first replace. `check`, when given, receives the staged temp paths (in target
    order) once everything is staged and before the first replace; whatever it raises
    propagates and nothing has changed. The directory sync after the last replace can fail
    with `ATOMIC_SYNC_FAILED`: the new files are then in place. `claim_dir` is where a host with
    no folder lock keeps its claim file (see `_external_claim`).
    """
    if not targets:
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    for target in targets:
        _require_component(target.path.name)
    reals = _resolve([t.path for t in targets])
    if len({r.parent for r in reals}) != 1:
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)

    def stage(staged: list[tuple[str, int]]) -> None:
        for t, real in zip(targets, reals, strict=True):
            _atomic._stage_bytes(real, t.data, t.private, staged)

    modes, privates = [t.mode for t in targets], [t.private for t in targets]
    kept = _run(reals, modes, privates, stage, check, None, claim_dir, BatchOutcome())
    if kept:
        raise AtomicWriteError(ATOMIC_ROLLBACK_INCOMPLETE, kept=tuple(Path(k).name for k in kept))


def publish_staged(
    targets: Sequence[StagedTarget],
    *,
    journal: BatchJournal | None,
    check: Callable[[list[Path]], None] | None = None,
    claim_dir: Path | None = None,
    outcome: BatchOutcome | None = None,
) -> None:
    """Move already written files onto their targets as one unit, journalled when asked.

    The same order and codes as `publish_local_targets`, except the files exist already and
    the targets may sit in several folders: each one is locked. With a `journal` the steps
    are: recover a crashed batch, back up, check and write the journal, sync it and the
    folders, replace each target, sync the folders, remove the journal and sync its folder
    (the commit), then drop the backups. Without one (a host with no folder lock) a rollback
    is in-process only. A fault after the commit never reports a failure: `outcome` says the
    batch committed and whether its cleanup failed. The staged files are removed on every
    outcome.
    """
    outcome = BatchOutcome() if outcome is None else outcome
    try:
        if not targets:
            raise AtomicWriteError(ATOMIC_BATCH_INVALID)
        for target in targets:
            # The same rules as at reserve time, so a link swapped in since is refused.
            if (
                _atomic.staged_destination(target.path) != target.path
                or target.staged.parent != target.path.parent
            ):
                raise AtomicWriteError(ATOMIC_BATCH_INVALID)
        if len({t.path for t in targets}) != len(targets):
            raise AtomicWriteError(ATOMIC_BATCH_INVALID)

        def stage(staged: list[tuple[str, int]]) -> None:
            for t in targets:
                _private_file.restrict_stage(str(t.staged))  # owner-only up to the publish
                staged.append((str(t.staged), t.created))

        modes, privates = [t.mode for t in targets], [t.private for t in targets]
        paths = [t.path for t in targets]
        if _run(paths, modes, privates, stage, check, journal, claim_dir, outcome):
            outcome.cleanup_failed = True
    finally:
        for target in targets:
            _unlink_quietly(target.staged)


def _resolve(paths: Sequence[Path]) -> list[Path]:
    """The real entry of each path, all distinct, or the coded refusal."""
    resolve_failed = False
    resolve_errno: int | None = None
    try:
        reals = [destination_entry(p, follow_final=True) for p in paths]
    except OSError as exc:
        resolve_failed, resolve_errno = True, exc.errno
    if resolve_failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, resolve_errno)
    if len(set(reals)) != len(reals):
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    return reals


def _plan(
    reals: Sequence[Path],
    existing: Sequence[os.stat_result | None],
    staged: Sequence[tuple[str, int]],
    privates: Sequence[bool],
    backups: Sequence[Path | None],
) -> list[BatchEntry]:
    """Build the one record of each target once every backup link exists: its backup name, the
    mode it is published with, and the identity of the stage and of the file the backup holds
    (read from the link, so it names the file a replace would remove)."""
    planned = []
    for real, old, (tmp, created), private, backup in zip(
        reals, existing, staged, privates, backups, strict=True
    ):
        held = None if backup is None else os.lstat(backup)
        planned.append(
            BatchEntry(
                real,
                Path(tmp),
                backup,
                _final_bits(tmp, old, private, created),
                file_id(tmp),
                None if held is None else (held.st_dev, held.st_ino),
            )
        )
    return planned


def _folders(reals: Sequence[Path], journal: BatchJournal | None) -> list[Path]:
    """Every folder the batch writes in: the journal's, then each destination's, once each."""
    found = [] if journal is None else [journal.folder]
    for real in reals:
        if real.parent not in found:
            found.append(real.parent)
    return found


def sync_folders(folders: Sequence[Path]) -> None:
    """Sync each folder; the first fault raises `ATOMIC_SYNC_FAILED`."""
    for folder in folders:
        _sync_directories(folder, None)


def _run(
    reals: Sequence[Path],
    modes: Sequence[WriteMode],
    privates: Sequence[bool],
    stage_files: Callable[[list[tuple[str, int]]], None],
    check: Callable[[list[Path]], None] | None,
    journal: BatchJournal | None,
    claim_dir: Path | None,
    outcome: BatchOutcome,
) -> list[str]:
    """The one locked publish, shared by both entries: see `publish_local_targets`.

    Returns the backups a committed batch could not remove; every other fault raises.
    """
    staged: list[tuple[str, int]] = []
    ledger = [_atomic._Entry(real) for real in reals]
    folders = _folders(reals, journal)
    stuck: list[str] = []
    left: list[str] = []
    kept: list[str] = []
    pending: BaseException | None = None
    failed_code = ATOMIC_WRITE_FAILED
    failed_errno: int | None = None
    began = False
    durable = journal is None  # with a journal, the commit is durable once its folder syncs
    sync_failed: AtomicWriteError | None = None
    try:
        with folder_locks(claim_dir) as hold:
            for folder in folders:
                hold(folder)
            try:
                if journal is not None:
                    journal.recover(hold)
                existing = [_existing(real) for real in reals]
                for mode, old in zip(modes, existing, strict=True):
                    if mode is WriteMode.CREATE_ONCE and old is not None:
                        raise AtomicWriteError(ATOMIC_TARGET_EXISTS)
                stage_files(staged)
                backups = [
                    None if old is None else Path(_atomic.backup_name(real))
                    for real, old in zip(reals, existing, strict=True)
                ]
                for entry, backup in zip(ledger, backups, strict=True):
                    _link_backup(entry, backup)
                if check is not None:
                    check([Path(tmp) for tmp, _created in staged])
                planned = _plan(reals, existing, staged, privates, backups)
                if journal is not None:
                    began = True  # set first: a begin that fails after its rename leaves a file
                    _before_commit(journal.begin, planned)
                for mode, entry, record in zip(modes, ledger, planned, strict=True):
                    # Marked before the replace: an interrupt that lands just after it must
                    # still find this target in the rollback.
                    entry.stage = _atomic._Stage.REPLACED
                    if not _atomic._publish(str(record.stage), entry.real, record.bits, mode):
                        entry.stage = _atomic._Stage.LINKED  # refused with nothing replaced
                        raise AtomicWriteError(ATOMIC_TARGET_EXISTS)
                if journal is not None:
                    try:
                        journal.retire()  # the one removal: every folder synced, then the journal
                        durable = True
                    except AtomicWriteError as exc:
                        if exc.code != _atomic.ATOMIC_SYNC_FAILED:
                            raise
                        sync_failed = exc  # published, but the commit may not survive a crash
                outcome.committed = True
            except BaseException as exc:
                if began and journal is not None and journal.retired:
                    outcome.committed = True  # the unlink was the commit point
                if outcome.committed:
                    raise  # nothing to undo; the cleanup below still runs
                try:
                    with _atomic.uninterrupted():
                        stuck, left = _atomic._rollback(ledger)
                        if began and not (stuck or left):
                            with contextlib.suppress(OSError, AtomicWriteError):
                                journal.retire()  # type: ignore[union-attr]
                except BaseException as second:
                    # A second interrupt: the first fault's text can name a path, so it is
                    # not chained onto the one that propagates.
                    second.__context__ = None
                    raise
                if stuck or left:
                    pass  # reported below, after the backups are left in place
                elif isinstance(exc, OSError):
                    failed_errno = exc.errno
                    if isinstance(exc, _TargetHeld):
                        failed_code = ATOMIC_TARGET_BUSY
                else:
                    raise
    except BaseException as exc:
        pending = exc
    # Cleanup runs outside the handler, so an interrupt in it is raised with no chained fault
    # (the fault's text can name a path). Backups settle first, and only once the commit is
    # durable: a journal that could come back after a crash still needs them. Every temp is
    # still tried after an interrupt, and only the first interrupt is raised once all cleanup
    # has run.
    if outcome.committed and not durable and sync_failed is None and journal is not None:
        try:  # an interrupt cut the commit's sync short: the backups go only once it is done
            _sync_directories(journal.folder, None)
            durable = True
        except AtomicWriteError as exc:
            sync_failed = exc
    kept, interrupted = _settle(ledger, outcome.committed and durable, staged)
    if interrupted is not None:
        interrupted.__context__ = None
        raise interrupted
    if pending is not None:
        raise pending
    if sync_failed is not None:
        raise sync_failed
    if not outcome.committed:
        if kept or left:
            raise AtomicWriteError(
                ATOMIC_ROLLBACK_INCOMPLETE,
                kept=tuple(Path(name).name for name in kept),
                left=tuple(left),
            )
        raise AtomicWriteError(failed_code, failed_errno)  # `failed` is set on this path
    if journal is None:
        sync_folders(folders)  # no journal: this sync is what makes the replaces durable
    elif _cleanup_sync_failed(folders):
        outcome.cleanup_failed = True
    return kept


def _cleanup_sync_failed(folders: Sequence[Path]) -> bool:
    """Sync the folders after the backups went; a fault is a cleanup fault (the commit is
    already durable)."""
    try:
        sync_folders(folders)
    except AtomicWriteError:
        return True
    return False


_P = ParamSpec("_P")


def _before_commit(work: Callable[_P, None], *args: _P.args, **kwargs: _P.kwargs) -> None:
    """Run a step that must finish before the commit. A sync fault here is a write failure: the
    batch is rolled back, so the sync code (which means "published") must not reach the caller."""
    failed: int | None = None
    try:
        work(*args, **kwargs)
    except AtomicWriteError as exc:
        if exc.code != _atomic.ATOMIC_SYNC_FAILED:
            raise
        failed = exc.errno or -1
    if failed is not None:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, failed if failed > 0 else None)


def _existing(real: Path) -> os.stat_result | None:
    try:
        return os.stat(real)
    except FileNotFoundError:
        return None


def _link_backup(entry: _atomic._Entry, backup: Path | None) -> None:
    """Make the hard-link backup of one target; the name is owned only once the link returns.

    The name is proposed first, so a failed link (`EEXIST`, `EPERM`, `EXDEV`, anything) leaves
    it unowned and whatever sits there untouched. An interrupt can land after the kernel made
    the link but before `os.link` returned; the fresh random name then shares the target's
    inode, which proves this run made it, so only that case is adopted.
    """
    if backup is None:
        entry.stage = _atomic._Stage.LINKED  # a new target needs no backup
        return
    name = str(backup)
    entry.backup = name
    try:
        _atomic._backup(entry.real, name)
    except BaseException:
        if _atomic._same_file(name, entry.real):
            entry.stage = _atomic._Stage.LINKED
        raise
    entry.stage = _atomic._Stage.LINKED


def _settle(
    ledger: Sequence[_atomic._Entry], committed: bool, staged: Sequence[tuple[str, int]]
) -> tuple[list[str], BaseException | None]:
    """The one cleanup decision, the same for every outcome and every `BaseException`.

    Only owned (`LINKED` or later) backups are considered; a proposed, unlinked name is never
    touched. An owned backup goes when the batch committed, when its target was restored from
    it, or when the target is still the backup's inode (nothing changed, so the backup holds
    nothing the target lacks). That identity is checked here, not trusted from the rollback.
    Anything else is a value-bearing old file: it stays and its name is returned, and so is a
    backup whose delete failed. Each entry runs under its own `try`: an interrupt in one never
    stops the others, and the first one is returned for the caller to re-raise. Every temp goes
    after the backups, and a first stop signal waits for all of it.
    """
    kept: list[str] = []
    interrupted: BaseException | None = None
    with _atomic.uninterrupted():
        for entry in ledger:
            backup = entry.backup
            if entry.stage < _atomic._Stage.LINKED or backup is None:
                continue
            try:
                if (
                    committed
                    or entry.stage is _atomic._Stage.RESTORED
                    or _atomic._same_file(backup, entry.real)
                ):
                    try:
                        os.unlink(backup)
                    except FileNotFoundError:
                        pass
                    except OSError:
                        kept.append(backup)
                else:
                    kept.append(backup)
                entry.stage = _atomic._Stage.SETTLED
            except BaseException as exc:
                kept.append(backup)  # unknown whether it went: report it rather than lose it
                if interrupted is None:
                    interrupted = exc
        for tmp, _created in staged:
            try:
                _unlink_quietly(tmp)
            except BaseException as exc:
                if interrupted is None:
                    interrupted = exc
    return kept, interrupted
