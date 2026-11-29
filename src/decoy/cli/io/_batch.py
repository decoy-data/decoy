"""The strict stage of a fixed folder: stage every output beside its target, then replace them
together under a rollback journal.

Pattern: SQLite's rollback journal (sqlite.org/atomiccommit.html). Back up each existing target
with a hard link, write and sync the journal, sync the folder, replace each target, remove the
journal as the commit point. A crash leaves the journal; the next open or deliver in that folder,
under the same folder lock, puts the old files back. The lock, the backups and the replaces are
`decoy._atomic_batch`; this module owns the journal and the stage that feeds it.

The journal is a private file of this protocol, not an engine record. Its reader is strict:
anything it does not recognise refuses the run and changes nothing.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from decoy import _atomic, _atomic_batch, _private_file
from decoy._atomic import ATOMIC_BATCH_INVALID, ATOMIC_SYNC_FAILED, AtomicWriteError, WriteMode
from decoy._atomic_batch import StagedTarget, publish_staged
from decoy.cli.io._layout import RunLayout
from decoy.cli.io._small_file import UnsafeFileError, read_small_file

if TYPE_CHECKING:
    from decoy_engine.publication import DeliveryReceipt, StageDecision

JOURNAL_NAME = ".decoy-batch.journal"
_MAX_JOURNAL_BYTES = 64 * 1024
_MAX_ENTRIES = 64
_STAGE_PREFIX = ".decoy-stage-"  # the name keeps its suffix, so a writer still sees `.gz`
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


def _entry(raw: object) -> tuple[str, str, str]:
    """One journal entry, checked against the shapes this module itself creates."""
    if not isinstance(raw, dict) or set(raw) != {"target", "backup", "staged"}:
        raise _refuse()
    target, backup, staged = raw["target"], raw["backup"], raw["staged"]
    if not all(isinstance(v, str) for v in (target, backup, staged)):
        raise _refuse()
    if not target or target in (".", "..") or any(c in target for c in "/\\\0"):
        raise _refuse()
    name = re.escape(target)
    if backup != "new" and not re.fullmatch(rf"\.{name}\.decoy-[0-9a-f]{{12}}\.bak", backup):
        raise _refuse()
    if staged != "drop" and not re.fullmatch(
        rf"{re.escape(_STAGE_PREFIX)}[0-9a-f]{{12}}\.{name}", staged
    ):
        raise _refuse()
    return target, backup, staged


def _parse(data: bytes) -> list[tuple[str, str, str]]:
    if len(data) > _MAX_JOURNAL_BYTES:
        raise _refuse()
    try:
        doc = json.loads(data)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or set(doc) != {"schema", "entries"}:
        raise _refuse()
    schema, entries = doc["schema"], doc["entries"]
    if type(schema) is not int or schema != 1:
        raise _refuse()
    if not isinstance(entries, list) or not 0 < len(entries) <= _MAX_ENTRIES:
        raise _refuse()
    found = [_entry(e) for e in entries]
    if len({t for t, _b, _s in found}) != len(found):
        raise _refuse()
    return found


class FolderJournal:
    """The rollback journal of one folder, as `decoy._atomic_batch.BatchJournal`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / JOURNAL_NAME
        self.rolled_back = False

    def begin(self, rows: Sequence[tuple[str, str | None, str]]) -> None:
        entries = [{"target": t, "backup": b or "new", "staged": s} for t, b, s in rows]
        data = json.dumps({"schema": 1, "entries": entries}).encode("utf-8")
        write_journal_file(self.path, data)

    def commit(self) -> None:
        self.path.unlink()

    def discard(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
        _atomic.fsync_directory(self.folder)

    def recover(self) -> None:
        """Undo a crashed batch, newest entry first, then remove the journal.

        The undo is the batch's own `_rollback`: it restores a backup, or removes a file the
        batch created. A backup that is already gone was restored by an earlier, cut-short
        recovery. If anything cannot be undone the journal stays for the next open.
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
        ledger = [self._entry(*e) for e in _parse(read.data)]
        stuck, left = _atomic._rollback([e for e in ledger if e is not None])
        if stuck or left:
            raise AtomicWriteError(
                _atomic.ATOMIC_ROLLBACK_INCOMPLETE, kept=tuple(stuck), left=tuple(left)
            )
        self._finish(read.data)

    def _entry(self, target: str, backup: str, staged: str) -> _atomic._Entry | None:
        with contextlib.suppress(FileNotFoundError):
            if staged != "drop":
                (self.folder / staged).unlink()
        real = self.folder / target
        kept = None if backup == "new" else str(self.folder / backup)
        if kept is not None and not os.path.lexists(kept):
            return None  # restored by an earlier recovery that stopped before the journal went
        return _atomic._Entry(real, kept, _atomic._Stage.REPLACED)

    def _finish(self, data: bytes) -> None:
        failed: int | None = None
        try:
            for _target, backup, _staged in _parse(data):
                if backup != "new":
                    with contextlib.suppress(FileNotFoundError):
                        (self.folder / backup).unlink()  # backup of an untouched target
            _atomic.fsync_directory(self.folder)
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


class BatchStage:
    """`SinkStage` for a fixed folder: writers fill staged names; `deliver` replaces them together.

    `mode` is `strict` where the folder lock is real. Without it a second run could roll back a
    live publisher's replace, so there is no journal and no recovery: an in-process rollback on a
    caught failure only, and `mode` says `in_place`.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        locked = _private_file.advisory_lock_available()
        self.mode: Literal["strict", "in_place"] = "strict" if locked else "in_place"
        self.recovery: Literal["none", "rolled_back", "refused"] = "none"
        self._journal = FolderJournal(folder) if locked else None
        self._slots: dict[Path, Path] = {}
        self._private: set[Path] = set()
        if self._journal is not None and folder.is_dir():
            self._recover_at_open(self._journal)

    def _recover_at_open(self, journal: FolderJournal) -> None:
        refused = False
        try:
            with _atomic_batch._folder_lock(self.folder, claim_dir()):
                journal.recover()
        except AtomicWriteError as exc:
            refused = exc.code == ATOMIC_BATCH_INVALID  # busy or unreadable: deliver decides
        if refused:
            self.recovery = "refused"
        elif journal.rolled_back:
            self.recovery = "rolled_back"

    def reserve(self, final: Path, *, private: bool = False) -> Path:
        """The staged name a writer fills for `final`, beside it."""
        staged = self._slots.get(final)
        if staged is None:
            final.parent.mkdir(parents=True, exist_ok=True)
            staged = final.parent / f"{_STAGE_PREFIX}{secrets.token_hex(6)}.{final.name}"
            self._slots[final] = staged
            if private:
                self._private.add(final)
        return staged

    def staged_for(self, final: Path) -> Path:
        return self._slots.get(final, final)

    def drop(self, final: Path) -> None:
        staged = self._slots.pop(final, None)
        if staged is not None:
            with contextlib.suppress(OSError):
                Path(staged).unlink()

    def abort(self) -> None:
        for staged in self._slots.values():
            with contextlib.suppress(OSError):
                Path(staged).unlink()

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
        if self._slots:
            targets = [
                StagedTarget(final, staged, private=final in self._private)
                for final, staged in self._slots.items()
            ]
            try:
                publish_staged(targets, journal=self._journal, claim_dir=claim_dir())
            except AtomicWriteError as exc:
                failure = exc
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
