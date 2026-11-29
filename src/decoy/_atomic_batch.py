"""The one-folder batch publish, split out of `_atomic` to keep that file under its size cap.

`publish_local_targets` publishes a few files of one folder as one rollback unit; the rules
are in `_atomic`'s docstring. This module depends on `_atomic` and `_atomic` never imports it.
Four steps that move or link a file (`_stage_bytes`, `_backup`, `_publish`, `_rollback`) stay
in `_atomic`, the one choke point for them, and are read off that module at call time, so a
test that patches `_atomic._publish` still reaches the batch. This module holds the folder
lock and the order of the steps.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from decoy import _atomic, _private_file
from decoy._atomic import (
    ATOMIC_BATCH_BUSY,
    ATOMIC_BATCH_INVALID,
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
    "BatchJournal",
    "LocalTarget",
    "StagedTarget",
    "publish_local_targets",
    "publish_staged",
]


@dataclass(frozen=True)
class LocalTarget:
    """One file of a `publish_local_targets` batch. `private` publishes it 0600."""

    path: Path
    data: bytes
    mode: WriteMode = WriteMode.REPLACE
    private: bool = False


@dataclass(frozen=True)
class StagedTarget:
    """One finished file of a `publish_staged` batch: `staged` moves onto `path`."""

    path: Path
    staged: Path
    mode: WriteMode = WriteMode.REPLACE
    private: bool = False  # published 0600, never the wider bits of the file it replaces


class BatchJournal(Protocol):
    """The rollback journal of one batch, kept by the caller. Every call runs under the lock.

    `recover` undoes a crashed batch; `begin` makes the journal durable (file, then folder)
    before the first replace, with one `(target, backup or None, staged)` row per target;
    `commit` removes it (the commit point); `discard` removes it after a complete rollback.
    """

    def recover(self) -> None: ...
    def begin(self, rows: Sequence[tuple[str, str | None, str]]) -> None: ...
    def commit(self) -> None: ...
    def discard(self) -> None: ...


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


@contextlib.contextmanager
def _folder_lock(directory: Path, claim_dir: Path | None = None) -> Iterator[None]:
    """Hold a non-blocking exclusive lock on the folder itself, so no loose lock file exists.

    Without `fcntl` (Windows) the exclusive claim is a file in Decoy's own state instead.
    """
    if not _private_file.advisory_lock_available():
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
    fails keeps its backup and raises `ATOMIC_ROLLBACK_INCOMPLETE` instead. A `CREATE_ONCE`
    target that exists once the lock is held is refused before anything changes. Lock, backup
    or staging failures also refuse before the first replace. `check`, when given, receives the
    staged temp paths (in target order) once everything is staged and before the first replace;
    whatever it raises propagates and nothing has changed. The directory sync after the
    last replace can fail with `ATOMIC_SYNC_FAILED`: the new files are then in place.
    `claim_dir` is where a host with no folder lock keeps its claim file (see `_external_claim`).
    """
    if not targets:
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    for target in targets:
        _require_component(target.path.name)
    reals, directory = _resolve([t.path for t in targets])
    privates = [t.private for t in targets]

    def stage() -> list[tuple[str, int]]:
        return [
            _atomic._stage_bytes(real, t.data, t.private)
            for t, real in zip(targets, reals, strict=True)
        ]

    _run(directory, reals, [t.mode for t in targets], privates, stage, check, None, claim_dir)


def publish_staged(
    targets: Sequence[StagedTarget],
    *,
    journal: BatchJournal | None,
    check: Callable[[list[Path]], None] | None = None,
    claim_dir: Path | None = None,
) -> None:
    """Move already written files onto their targets as one unit, journalled when asked.

    The same order and codes as `publish_local_targets`, except the files exist already (the
    caller's writers made them beside the targets). With a `journal` the steps are: recover a
    crashed batch, back up, write the journal, sync it and the folder, replace each target, sync
    the folder, remove the journal. Without one (a host with no folder lock) a rollback is
    in-process only. The staged files are removed on every outcome.
    """
    if not targets:
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    for target in targets:
        _require_component(target.path.name)
        if target.staged.parent != target.path.parent:
            raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    reals, directory = _resolve([t.path for t in targets])

    def stage() -> list[tuple[str, int]]:
        found: list[tuple[str, int]] = []
        for t in targets:
            created = stat.S_IMODE(t.staged.stat().st_mode)
            # A writer made this under the caller's umask; the publish opens it read-write.
            os.chmod(t.staged, created | stat.S_IRUSR | stat.S_IWUSR)
            found.append((str(t.staged), created))
        return found

    try:
        _run(
            directory,
            reals,
            [t.mode for t in targets],
            [t.private for t in targets],
            stage,
            check,
            journal,
            claim_dir,
        )
    finally:
        for target in targets:
            _unlink_quietly(target.staged)


def _resolve(paths: Sequence[Path]) -> tuple[list[Path], Path]:
    """The real entry of each path and their one folder, or the coded refusal."""
    resolve_failed = False
    resolve_errno: int | None = None
    try:
        reals = [destination_entry(p, follow_final=True) for p in paths]
    except OSError as exc:
        resolve_failed, resolve_errno = True, exc.errno
    if resolve_failed:
        raise AtomicWriteError(ATOMIC_WRITE_FAILED, resolve_errno)
    directory = reals[0].parent
    if any(r.parent != directory for r in reals) or len({r.name for r in reals}) != len(reals):
        raise AtomicWriteError(ATOMIC_BATCH_INVALID)
    return reals, directory


def _run(
    directory: Path,
    reals: Sequence[Path],
    modes: Sequence[WriteMode],
    privates: Sequence[bool],
    stage_files: Callable[[], list[tuple[str, int]]],
    check: Callable[[list[Path]], None] | None,
    journal: BatchJournal | None,
    claim_dir: Path | None,
) -> None:
    """The one locked publish, shared by both entries: see `publish_local_targets`."""
    staged: list[tuple[str, int]] = []
    ledger = [_atomic._Entry(real) for real in reals]
    stuck: list[str] = []
    left: list[str] = []
    kept: list[str] = []
    pending: BaseException | None = None
    committed = False
    failed = False
    failed_code = ATOMIC_WRITE_FAILED
    failed_errno: int | None = None
    began = False
    try:
        with _folder_lock(directory, claim_dir):
            try:
                if journal is not None:
                    journal.recover()
                existing = [_existing(real) for real in reals]
                for mode, old in zip(modes, existing, strict=True):
                    if mode is WriteMode.CREATE_ONCE and old is not None:
                        raise AtomicWriteError(ATOMIC_TARGET_EXISTS)
                staged.extend(stage_files())
                for entry, old in zip(ledger, existing, strict=True):
                    _link_backup(entry, old)
                if check is not None:
                    check([Path(tmp) for tmp, _created in staged])
                if journal is not None:
                    began = True  # set first: a begin that fails after its rename leaves a file
                    _before_commit(
                        journal.begin,
                        [
                            (
                                e.real.name,
                                None if e.backup is None else Path(e.backup).name,
                                Path(tmp).name,
                            )
                            for e, (tmp, _c) in zip(ledger, staged, strict=True)
                        ],
                    )
                for mode, private, entry, old, (tmp, created) in zip(
                    modes, privates, ledger, existing, staged, strict=True
                ):
                    bits = _final_bits(tmp, old, private, created)
                    # Marked before the replace: an interrupt that lands just after it must
                    # still find this target in the rollback.
                    entry.stage = _atomic._Stage.REPLACED
                    if not _atomic._publish(tmp, entry.real, bits, mode):
                        entry.stage = _atomic._Stage.LINKED  # refused with nothing replaced
                        raise AtomicWriteError(ATOMIC_TARGET_EXISTS)
                if journal is not None:
                    _before_commit(_sync_directories, directory, None)
                    journal.commit()
                committed = True
            except BaseException as exc:
                try:
                    stuck, left = _atomic._rollback(ledger)
                    if began and not (stuck or left):
                        with contextlib.suppress(OSError, AtomicWriteError):
                            journal.discard()  # type: ignore[union-attr]
                except BaseException as second:
                    # A second interrupt: the first fault's text can name a path, so it is
                    # not chained onto the one that propagates.
                    second.__context__ = None
                    raise
                if stuck or left:
                    pass  # reported below, after the backups are left in place
                elif isinstance(exc, OSError):
                    failed, failed_errno = True, exc.errno
                    if isinstance(exc, _TargetHeld):
                        failed_code = ATOMIC_TARGET_BUSY
                else:
                    raise
    except BaseException as exc:
        pending = exc
    # Cleanup runs outside the handler, so an interrupt in it is raised with no chained fault
    # (the fault's text can name a path). Backups settle first; every temp is still tried after
    # an interrupt, and only the first interrupt is raised once all cleanup has run.
    kept, interrupted = _settle(ledger, committed)
    for tmp, _created in staged:
        try:
            _unlink_quietly(tmp)
        except BaseException as exc:
            if interrupted is None:
                interrupted = exc
    if interrupted is not None:
        interrupted.__context__ = None
        raise interrupted
    if pending is not None:
        raise pending
    if kept or left:
        raise AtomicWriteError(
            ATOMIC_ROLLBACK_INCOMPLETE,
            kept=tuple(Path(name).name for name in kept),
            left=tuple(left),
        )
    if failed:
        raise AtomicWriteError(failed_code, failed_errno)
    _sync_directories(directory, None)


def _before_commit(work: Callable[..., None], *args: Any) -> None:
    """Run a step that must finish before the commit. A sync fault here is a write failure: the
    batch is rolled back, so the sync code (which means "published") must not reach the caller."""
    failed: int | None = None
    try:
        work(*args)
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


def _link_backup(entry: _atomic._Entry, old: os.stat_result | None) -> None:
    """Make the hard-link backup of one target; the name is owned only once the link returns.

    The name is proposed first, so a failed link (`EEXIST`, `EPERM`, `EXDEV`, anything) leaves
    it unowned and whatever sits there untouched. An interrupt can land after the kernel made
    the link but before `os.link` returned; the fresh random name then shares the target's
    inode, which proves this run made it, so only that case is adopted.
    """
    if old is None:
        entry.stage = _atomic._Stage.LINKED  # a new target needs no backup
        return
    name = _atomic._backup_name(entry.real)
    entry.backup = name
    try:
        _atomic._backup(entry.real, name)
    except BaseException:
        if _atomic._same_file(name, entry.real):
            entry.stage = _atomic._Stage.LINKED
        raise
    entry.stage = _atomic._Stage.LINKED


def _settle(
    ledger: Sequence[_atomic._Entry], committed: bool
) -> tuple[list[str], BaseException | None]:
    """The one cleanup decision, the same for every outcome and every `BaseException`.

    Only owned (`LINKED` or later) backups are considered; a proposed, unlinked name is never
    touched. An owned backup goes when the batch committed, when its target was restored from
    it, or when the target is still the backup's inode (nothing changed, so the backup holds
    nothing the target lacks). That identity is checked here, not trusted from the rollback.
    Anything else is a value-bearing old file: it stays and its name is returned, and so is a
    backup whose delete failed. Each entry runs under its own `try`: an interrupt in one never
    stops the others, and the first one is returned for the caller to re-raise.
    """
    kept: list[str] = []
    interrupted: BaseException | None = None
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
    return kept, interrupted
