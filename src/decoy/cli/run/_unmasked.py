"""Email addresses and IBANs in the columns a run passes through: counted on what it writes.

The engine says which written columns pass through and whether a cell holds one. This module only
counts rows, and reports them for the tables that went out. It never stops or changes a run.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from decoy._safe_messages import name_text, render
from decoy.cli.io import deliverable
from decoy.cli.run._context import delivery_withheld, sample_discarded
from decoy.cli.run._warning_codes import warning_entry
from decoy.ui.unmasked import passed_through_sentence

if TYPE_CHECKING:
    import pyarrow as pa

    from decoy.cli.run._context import RunContext

# Rows turned into Python text at a time, so memory does not grow with the table.
_BATCH_ROWS = 50_000
_INCOMPLETE = "The check of passed-through columns did not finish."


class UnmaskedCounter:
    """One run's counts: rows with a hit, by table, column position and kind."""

    def __init__(self, config: Mapping[str, Any]) -> None:
        self._config = config
        self.rows: dict[tuple[str, int, str, str], int] = {}
        self.failed = False

    def observe(self, table: str, data: pa.Table | pa.RecordBatch) -> None:
        """Count the rows of `data`, written for `table`. A failure ends the count for the run."""
        if self.failed:
            return
        try:
            self._count(table, data)
        except MemoryError:
            raise
        except Exception:  # the count is advice: the write it watches goes on
            self.failed = True

    def _count(self, table: str, data: pa.Table | pa.RecordBatch) -> None:
        import pyarrow as pa
        from decoy_engine.detection import contains_email, contains_iban
        from decoy_engine.verification import passthrough_columns

        left = passthrough_columns(self._config, table, data.schema.names)
        text = [
            (position, field.name)
            for position, field in enumerate(data.schema)
            if field.name in left and _is_text(field.type)
        ]
        if not text:
            return
        rows = pa.Table.from_batches([data]) if isinstance(data, pa.RecordBatch) else data
        for batch in rows.to_batches(max_chunksize=_BATCH_ROWS):
            for position, name in text:
                cells = batch.column(position).to_pylist()
                for kind, holds in (("email", contains_email), ("iban", contains_iban)):
                    hits = sum(1 for cell in cells if cell is not None and holds(cell))
                    if hits:
                        key = (table, position, name, kind)
                        self.rows[key] = self.rows.get(key, 0) + hits


def _is_text(arrow_type: pa.DataType) -> bool:
    import pyarrow as pa

    if pa.types.is_dictionary(arrow_type):
        arrow_type = arrow_type.value_type
    return pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type)


def unmasked_counter(ctx: RunContext) -> UnmaskedCounter:
    """The counter of this run, made on first use."""
    if ctx._unmasked is None:
        ctx._unmasked = UnmaskedCounter(ctx.config_dict)
    return ctx._unmasked


def unmasked_warnings(ctx: RunContext) -> list[dict]:
    """The counts as warnings of the run, for the tables it wrote. Every surface takes them from
    here. A column is named as the pipeline declares it, else by its position."""
    from decoy_engine.reasons.warning import UNMASKED_CHECK_INCOMPLETE, UNMASKED_VALUE_FOUND

    counter = ctx._unmasked
    if counter is None or delivery_withheld(ctx) or sample_discarded(ctx):
        return []
    written = deliverable(ctx.config_dict)
    declared = {
        t.get("name"): {c.get("name") for c in t.get("columns") or ()}
        for t in ctx.config_dict.get("tables") or ()
    }
    found = []
    for (table, position, name, kind), rows in counter.rows.items():
        if table not in written or counter.failed:
            continue
        shown = render(name_text(table))
        column = render(name_text(name)) if name in declared.get(table, ()) else f"#{position + 1}"
        found.append(
            warning_entry(
                UNMASKED_VALUE_FOUND,
                passed_through_sentence(shown, column, kind, rows),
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
