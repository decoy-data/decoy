"""The three placers of the delivery sink: how a kind turns a declared table into a path.

`Direct` (pass-through) and `Reserved` (the engine's strict stage) live here; the fixed folder's
placer is `StagedPlacer` in `cli/io/_batch.py`. Each one also names the folder the engine may
spill into (`spill_dir`), a fact of the stage kind.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from decoy.cli.io._layout import RunLayout

if TYPE_CHECKING:
    from decoy_engine.publication import DeliveryStage, StagedMember


class Placer(Protocol):
    """How one kind turns a declared table into a path the writer fills."""

    def place(self, table: str, raw: str) -> Path: ...
    def done(self, table: str, *, ok: bool) -> None: ...
    def staged(self, raw: str) -> Path: ...
    def report(self, final: Path, write: Callable[[Path], str | None]) -> str | None: ...
    def quarantine(self, config_dict: dict) -> str | None: ...
    def settle_quarantine(self, rows: int) -> None: ...
    def side(self, final: Path) -> Path | None: ...
    def spill_dir(self) -> Path: ...


class Direct:
    """Kind A pass-through: writers go straight to the placed path, as before."""

    def __init__(self, layout: RunLayout) -> None:
        self._layout = layout

    def place(self, table: str, raw: str) -> Path:
        return self._layout.place_target(raw)

    def done(self, table: str, *, ok: bool) -> None:
        return None

    def staged(self, raw: str) -> Path:
        return self._layout.place_target(raw)

    def report(self, final: Path, write: Callable[[Path], str | None]) -> str | None:
        return write(final)

    def quarantine(self, config_dict: dict) -> str | None:
        return self._layout.place_quarantine(config_dict)

    def settle_quarantine(self, rows: int) -> None:
        return None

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

    def report(self, final: Path, write: Callable[[Path], str | None]) -> str | None:
        member = self._stage.reserve(None, final.relative_to(self._root).as_posix(), "report")
        failed = write(member.path)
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
