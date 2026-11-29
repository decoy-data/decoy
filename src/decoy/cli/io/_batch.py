"""The strict stage of a fixed folder: stage every output beside its target, then replace them
together under a rollback journal.

Pattern: SQLite's rollback journal (sqlite.org/atomiccommit.html). Back up each existing target
with a hard link, write and sync the journal, sync the folder, replace each target, remove the
journal and sync its folder as the commit point, then drop the backups. A crash leaves the
journal; the next open or deliver in that folder, under the same folder locks, puts the old files
back. The locks, the backups, the replaces and the stage and backup names are
`decoy._atomic_batch`; this module owns the journal and the stage that feeds it.

The journal is a private file of this protocol, not an engine record. It holds every
`BatchEntry` in full (absolute paths), so recovery acts on exactly the files the batch named. Its
reader is strict: anything `encode` cannot make refuses the run and changes nothing.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from decoy import _atomic, _atomic_batch, _private_file
from decoy._atomic import ATOMIC_BATCH_INVALID, ATOMIC_SYNC_FAILED, AtomicWriteError, WriteMode
from decoy._atomic_batch import BatchEntry, BatchOutcome, StagedTarget, publish_staged
from decoy.cli.io._layout import RunLayout
from decoy.cli.io._small_file import UnsafeFileError, read_small_file

if TYPE_CHECKING:
    from decoy_engine.publication import DeliveryReceipt, StageDecision

JOURNAL_NAME = ".decoy-batch.journal"
_SCHEMA = 2
# One limit pair for the writer and the reader: `begin` reads its own bytes back with the
# reader before the first replace, so a journal the reader would refuse is never written.
_MAX_ENTRIES = 4096
_MAX_JOURNAL_BYTES = 4 * 1024 * 1024
_FAILED = "publication_failed"


def claim_dir() -> Path:
    """Where a host with no folder lock keeps its claim files: Decoy's own state, never an
    output folder. One root for every publisher, whatever the project, folder spelling or CLI
    entry point."""
    from decoy.distribution.layout import decoy_home

    return decoy_home() / "locks" / "batch"


def write_journal_file(path: Path, data: bytes) -> None:
    """The one journal write: atomic, create-only, synced with its folder."""
    _atomic.write_local_target(path, data, WriteMode.CREATE_ONCE)


def _refuse() -> AtomicWriteError:
    return AtomicWriteError(ATOMIC_BATCH_INVALID)


def encode(entries: Sequence[BatchEntry]) -> bytes:
    """The journal bytes: every field of every entry, nothing else."""
    rows = [
        {
            "destination": str(e.destination),
            "stage": str(e.stage),
            "backup": None if e.backup is None else str(e.backup),
            "mode": e.bits,
        }
        for e in entries
    ]
    return json.dumps({"schema": _SCHEMA, "entries": rows}).encode("utf-8")


def _absolute(raw: object) -> Path:
    """A path field: an absolute, normal path, as the writer records it."""
    if not isinstance(raw, str) or "\0" in raw:
        raise _refuse()
    if not Path(raw).is_absolute() or os.path.normpath(raw) != raw:
        raise _refuse()
    return Path(raw)


def _entry(raw: object) -> BatchEntry:
    """One journal entry, checked against the record and the names the batch itself makes."""
    if not isinstance(raw, dict) or set(raw) != {"destination", "stage", "backup", "mode"}:
        raise _refuse()
    destination, stage = _absolute(raw["destination"]), _absolute(raw["stage"])
    backup = None if raw["backup"] is None else _absolute(raw["backup"])
    bits = raw["mode"]
    if type(bits) is not int or not 0 <= bits <= 0o777:
        raise _refuse()
    if destination.parent == destination or not _atomic_batch.is_stage_for(destination, stage):
        raise _refuse()
    if backup is not None and not _atomic_batch.is_backup_for(destination, backup):
        raise _refuse()
    return BatchEntry(destination, stage, backup, bits)


def decode(data: bytes) -> list[BatchEntry]:
    """The entries of a journal, or `ATOMIC_BATCH_INVALID` for anything `encode` cannot make."""
    if len(data) > _MAX_JOURNAL_BYTES:
        raise _refuse()
    try:
        doc = json.loads(data)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or set(doc) != {"schema", "entries"}:
        raise _refuse()
    schema, entries = doc["schema"], doc["entries"]
    if type(schema) is not int or schema != _SCHEMA:
        raise _refuse()
    if not isinstance(entries, list) or not 0 < len(entries) <= _MAX_ENTRIES:
        raise _refuse()
    found = [_entry(e) for e in entries]
    if len({e.destination for e in found}) != len(found):
        raise _refuse()
    return found


class FolderJournal:
    """The rollback journal of one folder, as `decoy._atomic_batch.BatchJournal`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / JOURNAL_NAME
        self.rolled_back = False

    def begin(self, entries: Sequence[BatchEntry]) -> None:
        data = encode(entries)
        if decode(data) != list(entries):  # the reader must give back exactly what was written
            raise _refuse()
        write_journal_file(self.path, data)

    def commit(self) -> None:
        self.path.unlink()

    def discard(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
        _atomic.fsync_directory(self.folder)

    def recover(self, hold: Callable[[Path], None]) -> None:
        """Undo a crashed batch, newest entry first, then remove the journal.

        Every folder an entry names is locked through `hold` first. The undo restores a
        backup, or removes a file the batch created. If anything cannot be undone the journal
        stays for the next open.
        """
        unsafe = False
        read = None
        try:
            read = read_small_file(self.path, _MAX_JOURNAL_BYTES + 1)
        except UnsafeFileError:
            unsafe = True
        if unsafe:
            raise _refuse()
        if read is None:
            return
        if hasattr(os, "geteuid") and read.uid != os.geteuid():
            raise _refuse()  # a journal another user wrote is not ours to act on
        entries = decode(read.data)
        folders = sorted({e.destination.parent for e in entries})
        for folder in folders:
            hold(folder)
        stuck, left = _atomic_batch.roll_back(entries)
        if stuck or left:
            raise AtomicWriteError(
                _atomic.ATOMIC_ROLLBACK_INCOMPLETE, kept=tuple(stuck), left=tuple(left)
            )
        self._finish(entries, folders)

    def _finish(self, entries: Sequence[BatchEntry], folders: Sequence[Path]) -> None:
        failed: int | None = None
        try:
            for entry in entries:
                if entry.backup is not None:
                    with contextlib.suppress(FileNotFoundError):
                        entry.backup.unlink()  # backup of an untouched target
            for folder in folders:
                _atomic.fsync_directory(folder)
            self.path.unlink()
            _atomic.fsync_directory(self.folder)
        except OSError as exc:
            failed = exc.errno or -1
        if failed is not None:
            raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
        self.rolled_back = True


def receipt_for(exc: AtomicWriteError) -> DeliveryReceipt:
    """The one state of a failed batch. The files are in place only after a failed final sync;
    every other code left the old files (a kept journal finishes an incomplete undo)."""
    from decoy_engine.publication import DeliveryReceipt

    if exc.code == ATOMIC_SYNC_FAILED:
        return DeliveryReceipt("uncertain", "delivery_commit_uncertain")
    return DeliveryReceipt("nothing", _FAILED)


@dataclass(frozen=True)
class _Slot:
    """One reserved output: its real destination, the owner-only stage a writer fills, and
    the bits a new file gets at publish."""

    destination: Path
    stage: Path
    created: int
    private: bool


class BatchStage:
    """`SinkStage` for a fixed folder: writers fill staged names; `deliver` replaces them together.

    `mode` is `strict` where the folder lock is real. Without it a second run could roll back a
    live publisher's replace, so there is no journal and no recovery: an in-process rollback on a
    caught failure only, and `mode` says `in_place`. `cleanup_failed` is set when the batch
    committed but could not finish cleaning up after itself.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        locked = _private_file.advisory_lock_available()
        self.mode: Literal["strict", "in_place"] = "strict" if locked else "in_place"
        self.recovery: Literal["none", "rolled_back", "refused"] = "none"
        self.cleanup_failed = False
        self._journal = FolderJournal(folder) if locked else None
        self._slots: dict[Path, _Slot] = {}
        if self._journal is not None and folder.is_dir():
            self._recover_at_open(self._journal)

    def _recover_at_open(self, journal: FolderJournal) -> None:
        refused = False
        try:
            with _atomic_batch.folder_locks(claim_dir()) as hold:
                hold(self.folder)
                journal.recover(hold)
        except AtomicWriteError as exc:
            refused = exc.code == ATOMIC_BATCH_INVALID  # busy or unreadable: deliver decides
        if refused:
            self.recovery = "refused"
        elif journal.rolled_back:
            self.recovery = "rolled_back"

    def reserve(self, final: Path, *, private: bool = False) -> Path:
        """The owner-only stage a writer fills for `final`, beside the file it will replace.

        `final` is resolved once here by the writers' own destination rules; a target that
        cannot be staged, or a second spelling of a reserved one, is refused before any write.
        """
        slot = self._slots.get(final)
        if slot is None:
            failed: int | None = None
            try:
                final.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                failed = exc.errno or -1
            if failed is not None:
                raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
            destination = _atomic.staged_destination(final)
            if any(s.destination == destination for s in self._slots.values()):
                raise _refuse()
            try:
                stage, created = _atomic_batch.create_stage(destination)
            except OSError as exc:
                failed = exc.errno or -1
            if failed is not None:
                raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
            slot = self._slots[final] = _Slot(destination, stage, created, private)
        return slot.stage

    def staged_for(self, final: Path) -> Path:
        slot = self._slots.get(final)
        return final if slot is None else slot.stage

    def drop(self, final: Path) -> None:
        slot = self._slots.pop(final, None)
        if slot is not None:
            with contextlib.suppress(OSError):
                slot.stage.unlink()

    def abort(self) -> None:
        for slot in self._slots.values():
            with contextlib.suppress(OSError):
                slot.stage.unlink()

    def deliver(
        self,
        decision: StageDecision,
        before_visible: Callable[[], None],
        reconcile: Callable[[DeliveryReceipt], None] | None = None,
    ) -> DeliveryReceipt:
        from decoy_engine.publication import DeliveryReceipt

        if not decision.deliver:
            self.abort()
            return DeliveryReceipt("nothing")
        before_visible()
        failure: AtomicWriteError | None = None
        outcome = BatchOutcome()
        if self._slots:
            targets = [
                StagedTarget(s.destination, s.stage, s.created, private=s.private)
                for s in self._slots.values()
            ]
            try:
                publish_staged(
                    targets, journal=self._journal, claim_dir=claim_dir(), outcome=outcome
                )
            except AtomicWriteError as exc:
                failure = exc
            except BaseException:
                # An interrupt after the commit: the new files are live, so the run's own
                # files follow them before the interrupt goes on.
                if outcome.committed and reconcile is not None:
                    self.cleanup_failed = True
                    reconcile(DeliveryReceipt("delivered"))
                raise
        self.cleanup_failed = outcome.cleanup_failed
        receipt = DeliveryReceipt("delivered") if failure is None else receipt_for(failure)
        if reconcile is not None:
            reconcile(receipt)
        return receipt


class StagedPlacer:
    """The sink's `_Placer` for a fixed folder: every writer gets a staged name, never a final one."""

    def __init__(self, layout: RunLayout, stage: BatchStage) -> None:
        self._layout = layout
        self._stage = stage
        self._quarantine: Path | None = None

    def place(self, table: str, raw: str) -> Path:
        return self._stage.reserve(self._layout.place_target(raw))

    def done(self, table: str, *, ok: bool) -> None:
        return None

    def staged(self, raw: str) -> Path:
        return self._stage.staged_for(self._layout.place_target(raw))

    def report(self, final: Path, write: Callable[[Path], str | None]) -> str | None:
        return write(final)  # the implicit post-scan report keeps today's path

    def quarantine(self, config_dict: dict) -> str | None:
        raw = self._layout.place_quarantine(config_dict)
        if raw is None:
            return None
        self._quarantine = Path(raw)
        return str(self._stage.reserve(self._quarantine, private=True))  # raw rows

    def settle_quarantine(self, rows: int) -> None:
        if self._quarantine is not None and rows <= 0:
            self._stage.drop(self._quarantine)
