"""The three placers of the delivery sink: how a kind turns a declared table into a path.

`Direct` (pass-through) and `Reserved` (the engine's strict stage) live here; the fixed folder's
placer is `StagedPlacer` in `cli/io/_batch.py`. Each one also names the folder the engine may
spill into (`spill_dir`), a fact of the stage kind.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from decoy import _atomic, _atomic_batch
from decoy.cli.io._batch import BatchOutcome, BatchStage, publish_one
from decoy.cli.io._layout import RunLayout

if TYPE_CHECKING:
    from decoy_engine.publication import DeliveryStage, StagedMember
    from decoy_engine.safe_output import SafeText

    from decoy.cli.io.delivery._quarantine import FileFate
    from decoy.cli.io.delivery._report_destination import ReportDestination


class Placer(Protocol):
    """How one kind turns a declared table into a path the writer fills."""

    def place(self, table: str, raw: str) -> Path: ...
    def done(self, table: str, *, ok: bool) -> None: ...
    def staged(self, raw: str) -> Path: ...
    def report(
        self, final: ReportDestination, write: Callable[[ReportDestination], SafeText | None]
    ) -> SafeText | None: ...
    def quarantine(self, config_dict: dict) -> str | None: ...
    def settle_quarantine(self, rows: int) -> None: ...
    def side(self, final: Path) -> Path | None: ...
    def spill_dir(self) -> Path: ...


class Direct:
    """Kind A pass-through: writers go straight to the placed path, as before."""

    def __init__(self, layout: RunLayout) -> None:
        self._layout = layout
        self._quarantine: _atomic_batch.StagedTarget | None = None
        self._settled = False
        self.quarantine_fate: FileFate | None = None  # what this writer did with the rows
        self._tables: list[tuple[str, _atomic_batch.StagedTarget]] = []

    def place(self, table: str, raw: str) -> Path:
        return self._layout.place_target(raw)

    def done(self, table: str, *, ok: bool) -> None:
        return None

    def staged(self, raw: str) -> Path:
        return self._layout.place_target(raw)

    def report(
        self, final: ReportDestination, write: Callable[[ReportDestination], SafeText | None]
    ) -> SafeText | None:
        return write(final)

    def quarantine(self, config_dict: dict) -> str | None:
        """An owner-only stage beside the final file: the rows reach it only after the check."""
        raw = self._layout.place_quarantine(config_dict)
        if raw is None:
            return None
        final = _atomic.staged_destination(Path(raw))
        BatchStage.make_folder(final.parent)
        stage, created = _atomic_batch.create_stage(final)
        self._quarantine = _atomic_batch.StagedTarget(final, stage, created, private=True)
        self.quarantine_fate = "uncertain"
        return str(stage)

    def stage_table(self, name: str, final: Path) -> Path:
        """A stage beside the final file for one table; `take_tables` hands them over in order."""
        BatchStage.make_folder(final.parent)  # before the check: it cannot see a missing folder
        final = _atomic.staged_destination(final)
        stage, created = _atomic_batch.create_stage(final)
        self._tables.append((name, _atomic_batch.StagedTarget(final, stage, created)))
        return stage

    def take_tables(self) -> list[tuple[str, _atomic_batch.StagedTarget]]:
        pending, self._tables = self._tables, []
        return pending

    def drop(self, target: _atomic_batch.StagedTarget) -> None:
        self._drop(target)

    def settle_quarantine(self, rows: int) -> None:
        """Keep the staged rows for the publish after the tables, or drop an empty stage."""
        if self._quarantine is not None and rows <= 0:
            self.drop_quarantine()  # only this stage: the staged tables still publish
        elif rows > 0:
            self._settled = True

    def publish_quarantine(self) -> None:
        """Publish the staged rows. Called once every table is written, so a failed table
        write leaves nothing behind."""
        target, self._quarantine = self._quarantine, None
        if target is not None and self._settled:
            outcome = BatchOutcome()
            try:
                publish_one(target, outcome)
            finally:
                if outcome.committed:
                    self.quarantine_fate = "published"
        elif target is not None:
            self._discard(target)

    def drop_quarantine(self) -> None:
        target, self._quarantine = self._quarantine, None
        if target is not None:
            self._discard(target)

    def _discard(self, target: _atomic_batch.StagedTarget) -> None:
        self._drop(target)
        if not os.path.lexists(target.staged):
            self.quarantine_fate = "discarded"

    def abort(self) -> None:
        """A refused or failed run: staged tables and rows are removed, nothing reaches the folder."""
        self.drop_quarantine()
        for _name, staged in self.take_tables():
            self._drop(staged)

    @staticmethod
    def _drop(target: _atomic_batch.StagedTarget) -> None:
        with contextlib.suppress(OSError):
            target.staged.unlink()

    def side(self, final: Path) -> Path | None:
        return None

    def spill_dir(self) -> Path:
        """The folder the engine spills into: the run folder when there is one, else the base."""
        return self._layout.output_dir() or self._layout.base


class Reserved:
    """Kind R: every file is a reserved member of the engine stage."""

    def __init__(self, layout: RunLayout, stage: DeliveryStage) -> None:
        assert layout.run is not None
        self._layout = layout
        self._stage = stage
        self._root = layout.run.path
        self._members: dict[str, StagedMember] = {}  # by declared path, so a re-ask is the same
        self._tables: dict[str, str] = {}  # declared path to table
        self._by_table: dict[str, StagedMember] = {}
        self._quarantine: StagedMember | None = None

    def _relative(self, raw: str) -> str:
        return self._layout.place_target(raw).relative_to(self._root).as_posix()

    def place(self, table: str, raw: str) -> Path:
        member = self._members.get(raw)
        if member is None:
            member = self._stage.reserve(table, self._relative(raw), "table")
            self._members[raw] = member
            self._tables[raw] = table
            self._by_table[table] = member
        return member.path

    def done(self, table: str, *, ok: bool) -> None:
        member = self._by_table[table]
        if ok:
            member.complete()
        else:
            member.fail()

    def staged(self, raw: str) -> Path:
        """Where the claimed file sits in the unit stage: the bytes the bind publishes unchanged."""
        table = self._tables.get(raw)
        return self._stage.staged_path(table) if table else self._layout.place_target(raw)

    def report(
        self, final: ReportDestination, write: Callable[[ReportDestination], SafeText | None]
    ) -> SafeText | None:
        member = self._stage.reserve(None, final.path.relative_to(self._root).as_posix(), "report")
        failed = write(final.at(member.path))
        if failed is None:
            member.complete()
        else:
            member.fail()
        return failed

    def quarantine(self, config_dict: dict) -> str | None:
        raw = self._layout.place_quarantine(config_dict)
        if raw is None:
            return None
        relpath = Path(raw).relative_to(self._root).as_posix()
        self._quarantine = self._stage.reserve(None, relpath, "quarantine")
        return str(self._quarantine.path)

    def settle_quarantine(self, rows: int) -> None:
        if self._quarantine is None:
            return
        if rows > 0:
            self._quarantine.complete()
        else:
            self._quarantine.omit()

    def side(self, final: Path) -> Path | None:
        return None  # the engine's commit cannot take the evidence: it follows the bind

    def spill_dir(self) -> Path:
        """The stage's own scratch root: always discarded, never part of the run folder."""
        return self._stage.stage_dir()
