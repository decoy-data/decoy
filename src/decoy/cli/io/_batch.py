"""The strict stage of a fixed folder: stage every output beside its target, then replace them
together under a rollback journal.

Pattern: SQLite's rollback journal (sqlite.org/atomiccommit.html). Back up each existing target
with a hard link, write and sync the journal, sync the folder, replace each target, remove the
journal and sync its folder as the commit point, then drop the backups. A crash leaves the
journal; the next open or deliver in that folder, under the same folder locks, puts the old files
back. The locks, the backups, the replaces and the stage and backup names are
`decoy._atomic_batch`; this module owns the journal and the stage that feeds it.

The journal is a private file of this protocol, not an engine record. It holds every
`BatchEntry` in full, but a path is relative to the journal's own folder (so a moved project
recovers where it now is) and each file carries its identity (so recovery acts only on files
the batch made or replaced). Its reader is strict: anything `encode` cannot make refuses the run
and changes nothing.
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
from decoy._atomic import (
    ATOMIC_BATCH_INVALID,
    ATOMIC_ROLLBACK_INCOMPLETE,
    ATOMIC_SYNC_FAILED,
    AtomicWriteError,
    WriteMode,
)
from decoy._atomic_batch import BatchEntry, BatchOutcome, FileId, StagedTarget, publish_staged
from decoy.cli.io._layout import RunLayout
from decoy.cli.io._small_file import UnsafeFileError, read_small_file

if TYPE_CHECKING:
    from decoy_engine.publication import DeliveryReceipt, StageDecision
    from decoy_engine.safe_output import SafeText

    from decoy.cli.io.delivery._report_destination import ReportDestination

JOURNAL_NAME = ".decoy-batch.journal"
_SCHEMA = 3
# One limit pair for the writer and the reader: `begin` reads its own bytes back with the
# reader before the first replace, so a journal the reader would refuse is never written.
_MAX_ENTRIES = 4096
_MAX_JOURNAL_BYTES = 4 * 1024 * 1024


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


def encode(entries: Sequence[BatchEntry], folder: Path) -> bytes:
    """The journal bytes: every field of every entry, nothing else. Destinations are written
    relative to the real path of `folder`, the stage and backup as bare names."""
    base = str(_atomic.destination_entry(folder / JOURNAL_NAME).parent)
    rows = [
        {
            "destination": os.path.relpath(e.destination, base),
            "stage": e.stage.name,
            "backup": None if e.backup is None else e.backup.name,
            "mode": e.bits,
            "new": [e.new.dev, e.new.ino, e.new.size, e.new.mtime_ns],
            "old": None if e.old is None else list(e.old),
        }
        for e in entries
    ]
    return json.dumps({"schema": _SCHEMA, "entries": rows}).encode("utf-8")


def _relative(raw: object, base: str) -> Path:
    """The destination field: a normal relative path under `base` (`..` allowed), made absolute."""
    if not isinstance(raw, str) or not raw or "\0" in raw or raw == ".":
        raise _refuse()
    if Path(raw).is_absolute() or os.path.normpath(raw) != raw:
        raise _refuse()
    return Path(os.path.normpath(Path(base) / raw))


def _name(raw: object) -> str:
    """A stage or backup field: one bare file name."""
    if not isinstance(raw, str) or not raw or raw in {".", ".."}:
        raise _refuse()
    if "\0" in raw or any(sep in raw for sep in (os.sep, os.altsep) if sep):
        raise _refuse()  # the writer's own component rule: a backslash is a name on POSIX
    return raw


def _numbers(raw: object, count: int) -> list[int]:
    if not isinstance(raw, list) or len(raw) != count:
        raise _refuse()
    if any(type(n) is not int or n < 0 for n in raw):
        raise _refuse()
    return raw


def _entry(raw: object, base: str) -> BatchEntry:
    """One journal entry, checked against the record and the names the batch itself makes."""
    keys = {"destination", "stage", "backup", "mode", "new", "old"}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise _refuse()
    destination = _relative(raw["destination"], base)
    stage = destination.parent / _name(raw["stage"])
    backup = None if raw["backup"] is None else destination.parent / _name(raw["backup"])
    bits = raw["mode"]
    if type(bits) is not int or not 0 <= bits <= 0o777:
        raise _refuse()
    new = FileId(*_numbers(raw["new"], 4))
    old_ids = None if raw["old"] is None else _numbers(raw["old"], 2)
    if (backup is None) != (old_ids is None):
        raise _refuse()
    old = None if old_ids is None else (old_ids[0], old_ids[1])
    if destination.parent == destination or not _atomic_batch.is_stage_for(destination, stage):
        raise _refuse()
    if backup is not None and not _atomic_batch.is_backup_for(destination, backup):
        raise _refuse()
    return BatchEntry(destination, stage, backup, bits, new, old)


def decode(data: bytes, folder: Path) -> list[BatchEntry]:
    """The entries of a journal kept in `folder`, or `ATOMIC_BATCH_INVALID` for anything
    `encode` cannot make (a schema 2 journal with absolute paths included)."""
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
    base = str(_atomic.destination_entry(folder / JOURNAL_NAME).parent)
    found = [_entry(e, base) for e in entries]
    if len({e.destination for e in found}) != len(found):
        raise _refuse()
    return found


class FolderJournal:
    """The rollback journal of one folder, as `decoy._atomic_batch.BatchJournal`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / JOURNAL_NAME
        self.rolled_back = False
        self.retired = False  # the journal file is gone (set by `retire`, cleared by `recover`)
        self.mismatch = False  # the last `recover` found files that are not the batch's
        self._entries: list[BatchEntry] = []
        self._born: set[Path] = set()

    def also_sync(self, folders: Sequence[Path]) -> None:
        """Folders made for this batch's targets: their parents hold the new entries."""
        self._born.update(folders)

    def _folders(self) -> list[Path]:
        """Every folder the journal's entries touch (stage, backup and destination share one),
        and the parents of the folders the batch made."""
        return sorted({e.destination.parent for e in self._entries} | self._born)

    def begin(self, entries: Sequence[BatchEntry]) -> None:
        """Write the journal, then sync every folder the entries touch, so the stages and the
        backup links are durable before the first replace."""
        self._entries = list(entries)
        self.retired = False
        try:
            data = encode(entries, self.folder)
            refused = False
        except ValueError:
            refused = True
        if refused:  # outside the block: the refusal carries no context
            raise _refuse()
        if decode(data, self.folder) != list(entries):  # the reader must give back what was written
            raise _refuse()
        write_journal_file(self.path, data)
        _atomic_batch.sync_folders(self._folders())

    def retire(self) -> None:
        """The one removal of the journal: sync every folder of the entries, unlink it, sync its
        folder. A fault before the unlink keeps the journal (`ATOMIC_WRITE_FAILED`); one in the
        last sync is `ATOMIC_SYNC_FAILED` and the journal is already gone."""
        failed: int | None = None
        try:
            _atomic_batch.sync_folders(self._folders())
            with contextlib.suppress(FileNotFoundError):
                self.path.unlink()
            self.retired = True
        except (AtomicWriteError, OSError) as exc:
            failed = exc.errno or -1
        if failed is not None:
            raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
        _atomic_batch.sync_folders([self.folder])

    def _on_mismatch(self) -> AtomicWriteError:
        """What a journal whose files are not the batch's does: the run stops, nothing was
        changed and the journal stays, so the user can look and delete it. The one place that
        decides this; renaming the journal aside with a warning would replace this body."""
        self.mismatch = True
        return _refuse()

    def recover(self, hold: Callable[[Path], None]) -> None:
        """Undo a crashed batch, then remove the journal.

        Every folder an entry names is locked through `hold` first. `undo` changes files only
        when each one is proven to be the batch's; otherwise nothing changes and the journal
        stays. If a restore fails the journal stays for the next open.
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
        entries = decode(read.data, self.folder)
        self._entries = entries
        folders = self._folders()
        if not all(f.is_dir() for f in folders):
            raise self._on_mismatch()  # a folder the batch wrote in is gone: nothing to prove
        for folder in folders:
            hold(folder)
        if not _atomic_batch.undo(entries):
            raise self._on_mismatch()
        failed: int | None = None
        try:
            self.retire()
        except AtomicWriteError as exc:
            failed = exc.errno or -1
        if failed is not None:  # a failed final sync is not a commit here: report it as a failure
            raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)
        self.retired = False  # a rollback is not a commit
        self.rolled_back = True


def receipt_for(exc: AtomicWriteError) -> DeliveryReceipt:
    """The one state of a failed batch. The files are in place only after a failed final sync;
    every other code left the old files (a kept journal finishes an incomplete undo)."""
    from decoy_engine.publication import DeliveryReceipt
    from decoy_engine.reasons.decoy import PUBLICATION_FAILED

    if exc.code == ATOMIC_SYNC_FAILED:
        return DeliveryReceipt("uncertain", "delivery_commit_uncertain")
    return DeliveryReceipt("nothing", PUBLICATION_FAILED)


@dataclass(frozen=True)
class _Slot:
    """One reserved output: its real destination, the owner-only stage a writer fills, and
    the bits a new file gets at publish."""

    destination: Path
    stage: Path
    created: int
    private: bool


def publish_one(
    target: StagedTarget,
    outcome: BatchOutcome | None = None,
    *,
    placing: Callable[[], None] = lambda: None,
) -> None:
    """Publish one staged file by itself (the pass-through placer's quarantine rows), under the
    same claim folder as a batch."""
    publish_staged([target], journal=None, placing=placing, claim_dir=claim_dir(), outcome=outcome)


class BatchStage:
    """`SinkStage` for a fixed folder: writers fill staged names; `deliver` replaces them together.

    `mode` is `strict` where the folder lock is real. Without it a second run could roll back a
    live publisher's replace, so there is no journal and no recovery: an in-process rollback on a
    caught failure only, and `mode` says `in_place`. `cleanup_failed` is set when the batch
    committed but could not finish cleaning up after itself.
    """

    # The sink's commit point, called with the folders locked and nothing replaced yet.
    at_commit: Callable[[], None] = staticmethod(lambda: None)
    placing: Callable[[], None] = staticmethod(lambda: None)  # right before a replacement
    incomplete = False  # the folder can hold files of two runs: a roll-back is not whole

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        locked = _private_file.advisory_lock_available()
        self.mode: Literal["strict", "in_place"] = "strict" if locked else "in_place"
        self.recovery: Literal["none", "rolled_back", "refused"] = "none"
        self.recovery_failed = False  # the journal could not be applied (busy, or a restore failed)
        self.journal_mismatch = False  # "refused" because the files were not the batch's
        self.cleanup_failed = False
        self._journal = FolderJournal(folder) if locked else None
        self._slots: dict[Path, _Slot] = {}
        self._born: set[Path] = set()
        if self._journal is not None and folder.is_dir():
            self._recover_at_open(self._journal)

    def _recover_at_open(self, journal: FolderJournal) -> None:
        refused = False
        try:
            self._recover_locked(journal)
        except AtomicWriteError as exc:
            refused = exc.code == ATOMIC_BATCH_INVALID  # busy or unreadable: deliver decides
            self.recovery_failed = not refused
        if refused:
            self.recovery = "refused"
            self.journal_mismatch = journal.mismatch
        elif journal.rolled_back:
            self.recovery = "rolled_back"

    def _recover_locked(self, journal: FolderJournal) -> None:
        with _atomic_batch.folder_locks(claim_dir()) as hold:
            hold(self.folder)
            journal.recover(hold)

    def make(self, folder: Path) -> None:
        """`make_folder`, remembering the parents it makes for this batch's journal sync."""
        self.make_folder(folder, self._born)

    @staticmethod
    def make_folder(folder: Path, born: set[Path] | None = None) -> None:
        """`mkdir -p` for a target's folder. The parent of each folder it makes is added to
        `born`: its entry for the new folder has to reach the disk before the journal goes."""
        failed: int | None = None
        try:
            probe = folder
            while not probe.exists() and probe != probe.parent:
                if born is not None:
                    born.add(probe.parent)
                probe = probe.parent
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            failed = exc.errno or -1
        if failed is not None:
            raise AtomicWriteError(_atomic.ATOMIC_WRITE_FAILED, failed if failed > 0 else None)

    @staticmethod
    def _destination(final: Path) -> Path:
        """The one destination rule: a FIFO, device or fd alias is refused here, whatever is
        written to it and whether or not a slot is ever reserved."""
        return _atomic.staged_destination(final)

    def check(self, final: Path) -> None:
        """Refuse an unstageable destination before any read, an empty stream included. A folder
        that does not exist yet holds nothing to refuse, and this makes no folder."""
        if final.parent.exists():
            self._destination(final)

    def reserve(self, final: Path, *, private: bool = False) -> Path:
        """The owner-only stage a writer fills for `final`, beside the file it will replace.

        `final` is resolved once here by the writers' own destination rules; a target that
        cannot be staged, or a second spelling of a reserved one, is refused before any write.
        """
        slot = self._slots.get(final)
        if slot is None:
            failed: int | None = None
            self.make(final.parent)
            destination = self._destination(final)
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

    def _retry_recovery(self) -> AtomicWriteError | None:
        """Opening the folder could not apply a leftover journal: try once more under the folder
        locks. It runs before `before_visible`, so the evidence fingerprints the files as the
        retry leaves them, and a run with no slot (every CSV source empty) still fails here. A
        resolved journal makes the later `publish_staged` recovery a no-op."""
        if not self.recovery_failed or self._journal is None:
            return None
        try:
            self._recover_locked(self._journal)
        except AtomicWriteError as exc:
            return exc
        return None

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
        failure = self._retry_recovery()
        before_visible()
        if failure is not None:
            self.incomplete = True  # a leftover journal: the folder can hold files of two runs
            self.abort()  # every slot, including a side file reserved while `before_visible` ran
        elif not self._slots:
            self.at_commit()
        outcome = BatchOutcome()
        if self._slots and failure is None:
            targets = [
                StagedTarget(s.destination, s.stage, s.created, private=s.private)
                for s in self._slots.values()
            ]
            if self._journal is not None:
                self._journal.also_sync(sorted(self._born))
            try:
                publish_staged(
                    targets,
                    journal=self._journal,
                    placing=self.placing,
                    claim_dir=claim_dir(),
                    outcome=outcome,
                    check=lambda _staged: self.at_commit(),  # locked, checked, nothing replaced
                )
            except AtomicWriteError as exc:
                failure = exc
                self.incomplete = exc.code == ATOMIC_ROLLBACK_INCOMPLETE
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
        final = self._layout.place_target(raw)
        return self._stage.reserve(final, private=self._layout.private_tables)

    def check(self, raw: str) -> None:
        self._stage.check(self._layout.place_target(raw))

    def done(self, table: str, *, ok: bool) -> None:
        return None

    def staged(self, raw: str) -> Path:
        return self._stage.staged_for(self._layout.place_target(raw))

    def report(
        self, final: ReportDestination, write: Callable[[ReportDestination], SafeText | None]
    ) -> SafeText | None:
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

    def side(self, final: Path) -> Path | None:
        """The owner-only stage of a file that is not a table output (the evidence file, an
        explicit `--integrity-out`), a member of the same batch, so it goes live at the same
        commit or not at all. None for a target that is written through (a pipe or an fd alias):
        it cannot be withheld, so the caller writes it after the commit as before."""
        self._stage.make(final.parent)  # the class of a path needs its folder to exist
        if _atomic.is_written_through(final):
            return None
        return self._stage.reserve(final, private=True)

    def spill_dir(self) -> Path:
        """The batch folder, made first the way `reserve` makes it. A missing `--out-dir` is
        made owner-only, as the first relative placement does, since the engine may spill
        before any target is placed."""
        folder = self._stage.folder
        if folder == self._layout.contained_base:
            RunLayout.out_dir(folder, create=True)
        else:
            self._stage.make(folder)
        return folder
