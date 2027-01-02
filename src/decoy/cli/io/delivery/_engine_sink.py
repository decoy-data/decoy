"""The engine's `TransactionalSink` for a `decoy run`, as an adapter over the run's `DeliverySink`.

The engine pushes each streamed table here as record batches. Every write goes through
`DeliverySink.write_chunked`, which fills a reserved slot, a staged name or, on the
pass-through, a staged name beside the final file. Nothing here stages, publishes or removes a file: `commit` and
`abort` do no I/O, and `DeliverySink.deliver` stays the one publish.

This module imports nothing from `decoy.cli.run`; the caller hands it plain arguments.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pyarrow as pa

from decoy.cli.io._layout import RunLayout, declared_file_path
from decoy.cli.io._published import Ledger
from decoy.cli.io._targets import resolve_target_format

if TYPE_CHECKING:
    from decoy_engine.fileaccess import ScratchArena

    from decoy.cli.io._delivery import DeliverySink

# Fixed texts: an error here never names a table or a value.
_CLOSED = "the target sink no longer takes writes"
_TWICE = "the target sink was asked to write one table twice"
_NOT_OPEN = "the target sink was not open"
_RESIDENT_AFTER_COMMIT = "the engine returned resident tables after it streamed to the sink"
_PLANNING = "the planning sink takes no writes"


class TargetSink:
    """States: `open`, then `committed` or `aborted`; `planning` is the `--explain-plan` stand-in."""

    # `write_chunked_output` pulls one chunk at a time and never concatenates, so the engine's
    # marker for a sink that keeps its memory bounded is true here.
    bounded_write_batches = True
    # Set per run. True asks the engine to check the keys it writes here before the run may
    # publish; the engine then refuses a run it cannot check. A `--chunked` run leaves it False:
    # it streams linked tables unchecked and says so.
    gate_checks_written_keys = False

    def __init__(
        self,
        delivery: DeliverySink,
        config_dict: dict,
        layout: RunLayout,
        ledger: Ledger,
        on_scratch_retained: Callable[[], None] | None = None,
        *,
        chunked: bool = False,
        observe: Callable[[str, pa.RecordBatch], None] | None = None,
        check_keys: bool = False,
    ) -> None:
        self.gate_checks_written_keys = check_keys
        targets = config_dict.get("targets")
        self._targets: dict = targets if isinstance(targets, dict) else {}
        sources = config_dict.get("sources")
        self._sources: dict = sources if isinstance(sources, dict) else {}
        self._delivery = delivery
        # A `--chunked` run publishes nothing for an empty source that is not a CSV, as that run
        # always did; a plain run writes the header of the empty table it would have returned.
        self._chunked = chunked
        self._observe = observe  # told of each batch written
        self._layout = layout
        self._ledger = ledger
        self._state: Literal["open", "committed", "aborted", "planning"] = "open"
        self._seen: set[str] = set()
        self._rows: dict[str, int] = {}
        # The hold-back's one arena, opened at the first spill and reclaimed with the sink.
        self._arena: ScratchArena | None = None
        self._on_retained = on_scratch_retained
        self.scratch_retained = False
        self.open_spill_scratch: Callable[[], ScratchArena] = functools.cache(self._open_scratch)

    @classmethod
    def for_planning(cls, *, check_keys: bool = False) -> TargetSink:
        """The stand-in `--explain-plan` hands the planner, which reads only the sink's kind.

        It needs no delivery, layout, ledger or scratch. Every write and `commit` refuses with a
        fixed text before it looks at its arguments; `abort` does nothing."""
        sink = cls.__new__(cls)
        sink._state = "planning"
        sink.gate_checks_written_keys = check_keys
        return sink

    def _open_scratch(self) -> ScratchArena:
        """The engine's scratch arena, made in the stage kind's spill folder (`spill_parent`)."""
        # Imported here: the engine stays out of CLI startup (see the library and ci import tests).
        from decoy_engine.fileaccess import ScratchArena

        self._arena = ScratchArena.fresh(under=self.spill_parent)
        return self._arena

    def _reclaim_scratch(self) -> None:
        """Remove the arena. A failed removal is reported, never raised: the run's own error,
        if any, must stay the one that surfaces. The report names no path and no size."""
        arena, self._arena = self._arena, None
        if arena is None:
            return
        try:
            retained = arena.reclaim().disposition.value != "removed"
        except OSError:  # the arena's opener never raises anything else from `reclaim`
            retained = True
        if retained:
            self.scratch_retained = True
            if self._on_retained is not None:
                self._on_retained()

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        """Stream one table to its declared file target; count its rows. A table with no file
        target is consumed and counted only."""
        if self._state == "planning":
            raise RuntimeError(_PLANNING)
        refusal = _CLOSED if self._state != "open" else _TWICE if table in self._seen else None
        if refusal is not None:
            raise RuntimeError(refusal)  # outside any handler: no cause, no context
        self._seen.add(table)
        entry = self._targets.get(table)
        raw = declared_file_path(entry)
        count = 0

        def chunks(csv_header_only: bool) -> Iterator[pa.Table]:
            nonlocal count
            yielded = False
            for batch in batches:
                count += batch.num_rows
                if self._observe is not None:
                    self._observe(table, batch)
                yielded = True
                yield pa.Table.from_batches([batch], schema=schema)
            if csv_header_only and not yielded:
                yield schema.empty_table()  # a slot is reserved and the header is written

        if raw is None:
            for _ in chunks(False):
                pass
        else:
            assert isinstance(entry, dict)  # `declared_file_path` found a path in it
            fmt = resolve_target_format(table, entry)
            stream = chunks(fmt == "csv" and self._header_for_empty(table))
            try:
                self._delivery.write_chunked(
                    stream,
                    fmt,
                    raw,
                    table,
                    empty_schema=lambda: schema,
                    ledger=self._ledger,
                )
            finally:
                stream.close()  # a refusal part-way must not leave the engine's batches open
        self._rows[table] = count

    def _header_for_empty(self, table: str) -> bool:
        """Whether a CSV target of `table` gets its header when no batch arrives. A plain run
        always does; a `--chunked` run only for a CSV source (a Parquet source with no row
        publishes nothing and leaves the old file alone)."""
        if not self._chunked:
            return True
        entry = self._sources.get(table)
        return isinstance(entry, dict) and entry.get("format") == "csv"

    def write(self, table: str, data: pa.Table) -> None:
        if self._state == "planning":
            raise RuntimeError(_PLANNING)
        self.write_batches(table, data.to_batches(), schema=data.schema)

    def commit(self) -> None:
        if self._state == "planning":
            raise RuntimeError(_PLANNING)
        if self._state != "open":
            raise RuntimeError(_NOT_OPEN)
        self._state = "committed"
        self._reclaim_scratch()

    def abort(self) -> None:
        """Never raises; the delivery sink aborts the stage. Only the spill arena closes here."""
        if self._state == "planning":
            return
        self._state = "aborted"
        self._reclaim_scratch()

    def release(self) -> None:
        """End a sink the engine left open. The engine aborts a failed run, but a route that
        catches only `Exception` skips it on Ctrl-C, so the run's end calls this. A no-op once
        the sink committed or aborted."""
        if self._state == "open":
            self.abort()

    def stage_resident(self, outputs: Mapping[str, pa.Table]) -> None:
        """Write the tables the engine returned resident, through the same seam.

        A run that streamed into the sink commits and returns no outputs; a run that stayed
        resident never commits. Resident tables after a commit mean that rule broke.
        """
        if self._state == "aborted":
            raise RuntimeError(_CLOSED)
        if self._state == "committed":
            if outputs:
                raise RuntimeError(_RESIDENT_AFTER_COMMIT)
            return
        for table, data in outputs.items():
            if table not in self._seen:
                self.write(table, data)

    def rows_written(self) -> dict[str, int]:
        """Rows per table the sink saw, targeted or not (a streamed table has no output)."""
        return dict(self._rows)

    @property
    def spill_parent(self) -> Path:
        """Where the engine may spill, by the stage kind. Never None."""
        return self._delivery.spill_dir()

    def committed_table_path(self, table: str) -> Path:
        """The path the table is published to; a directory for a table with no file target, so
        the engine's quarantine guard never reads a missing path."""
        raw = declared_file_path(self._targets.get(table))
        return self.spill_parent if raw is None else self._layout.place_target(raw)
