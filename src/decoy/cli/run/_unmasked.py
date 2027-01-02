"""Email addresses and IBANs in the columns that go out unmasked: counted on what a run writes.

The engine says which written columns go out unmasked and whether a cell holds one. This module only
counts rows, and reports them for the tables that went out. It never stops or changes a run.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from decoy._safe_messages import name_text, render
from decoy._safe_slots import name_refused
from decoy.cli.io import deliverable
from decoy.cli.run._context import delivery_withheld, sample_discarded
from decoy.cli.run._warning_codes import warning_entry
from decoy.ui.unmasked import unmasked_value_sentence

if TYPE_CHECKING:
    import pyarrow as pa

    from decoy.cli.run._context import RunContext

_INCOMPLETE = "The check of unmasked columns did not finish."


def _advice_failures() -> tuple[type[BaseException], ...]:
    """What the count can meet: an Arrow failure, an engine refusal of the config, a value or key it
    cannot read, and running out of memory (`MemoryError`, which the write it watches must survive).
    Any other error is a fault in the run and is not hidden."""
    import pyarrow as pa
    from decoy_engine.errors import DecoyError

    return (
        pa.ArrowException,
        DecoyError,
        MemoryError,
        ValueError,
        TypeError,
        KeyError,
        ArithmeticError,
    )


class UnmaskedCounter:
    """One run's counts: rows with a hit, by table, column position and kind."""

    def __init__(self, config: Mapping[str, Any]) -> None:
        self._config = config
        self.rows: dict[tuple[str, int, str, str], int] = {}
        self.failed = False
        self._asked: dict[tuple[str, tuple[str, ...]], list[tuple[int, str]]] = {}

    def observe(self, table: str, data: pa.Table | pa.RecordBatch) -> None:
        """Count the rows of `data`, written for `table`. A failure ends the count for the run."""
        if self.failed:
            return
        try:
            self._count(table, data)
        except _advice_failures():  # the count is advice: the write it watches goes on
            self.failed = True

    def _count(self, table: str, data: pa.Table | pa.RecordBatch) -> None:
        from decoy_engine.detection import count_holding_rows

        for position, name in self._left(table, data.schema.names):
            for kind, rows in count_holding_rows(data.column(position)).items():
                key = (table, position, name, kind)
                self.rows[key] = self.rows.get(key, 0) + rows

    def _left(self, table: str, names: list[str]) -> list[tuple[int, str]]:
        """The written columns that go out unmasked, asked once per table and shape."""
        from decoy_engine.verification import passthrough_columns

        shape = (table, tuple(names))
        if shape not in self._asked:
            left = passthrough_columns(self._config, table, names)
            self._asked[shape] = [(at, name) for at, name in enumerate(names) if name in left]
        return self._asked[shape]


def unmasked_counter(ctx: RunContext) -> UnmaskedCounter:
    """The counter of this run, made on first use."""
    if ctx._unmasked is None:
        ctx._unmasked = UnmaskedCounter(ctx.config_dict)
    return ctx._unmasked


def unmasked_warnings(ctx: RunContext) -> list[dict]:
    """The counts as warnings of the run, for the tables it wrote. Every surface takes them from
    here. A column is named as the pipeline declares it, else by its position."""
    from decoy_engine.reasons.warning import (
        UNMASKED_CHECK_INCOMPLETE,
        UNMASKED_EMAIL_FOUND,
        UNMASKED_IBAN_FOUND,
    )

    counter = ctx._unmasked
    if counter is None or delivery_withheld(ctx) or sample_discarded(ctx):
        return []
    written = deliverable(ctx.config_dict)
    tables = [t.get("name") for t in ctx.config_dict.get("tables") or ()]
    # Names the pipeline states itself: its column entries and the columns its `derive`s make.
    declared = {
        t.get("name"): {c.get("name") for c in t.get("columns") or ()}
        | {op.get("column") for op in t.get("transforms") or () if op.get("op") == "derive"}
        for t in ctx.config_dict.get("tables") or ()
    }
    codes = {"email": UNMASKED_EMAIL_FOUND, "iban": UNMASKED_IBAN_FOUND}
    found = []
    for (table, position, name, kind), rows in counter.rows.items():
        if table not in written or counter.failed:
            continue
        # A name the display rule refuses would read `<withheld>` and merge with its neighbours:
        # it is shown by its position, as a name the pipeline does not declare is.
        shown = f"#{tables.index(table) + 1}" if name_refused(table) else render(name_text(table))
        named = name in declared.get(table, ()) and not name_refused(name)
        column = render(name_text(name)) if named else f"#{position + 1}"
        found.append(
            warning_entry(
                codes[kind],
                unmasked_value_sentence(shown, column, kind, rows),
                table=shown,
                column=column,
                detail={"kind": kind, "rows": rows},
            )
        )
    if counter.failed:
        found.append(warning_entry(UNMASKED_CHECK_INCOMPLETE, _INCOMPLETE))
    return found


def unmasked_result_entries(ctx: RunContext) -> list[dict]:
    """The same warnings as the run result counts them: one entry each, its rows as `count`."""
    return [
        {
            "code": w["code"],
            "table": w.get("table"),
            "column": w.get("column"),
            "count": w.get("detail", {}).get("rows", 1),
        }
        for w in unmasked_warnings(ctx)
    ]
