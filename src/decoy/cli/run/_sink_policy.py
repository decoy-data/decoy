"""Whether a plain `decoy run` hands the engine the target sink, and what it records after.

`sink_unused_reason` is the one predicate: `None` means pass the sink, otherwise one reason code
from `SINK_UNUSED_CODES`, checked in that order. It never refuses a run. The reason is recorded
as the run's `Sink` fact (`ctx._sink_fact`), so a run that streams and a run that cannot say so
in the same words.
"""

from __future__ import annotations

from collections.abc import Mapping, Sized
from typing import TYPE_CHECKING, Protocol

from decoy.cli.extras import CLOUD_ENDPOINT_TYPES
from decoy.cli.io import STREAMING_UNSUPPORTED as _STREAMING_UNSUPPORTED
from decoy.cli.io import (
    TargetSink,
    declared_file_path,
    resolve_target_format,
    table_records,
    target_format_issues,
)
from decoy.cli.run._unmasked import unmasked_counter

if TYPE_CHECKING:
    from decoy.cli.run._context import RunContext

VAULT = "run.sink_unused.vault"
POST_SCAN = "run.sink_unused.post_scan"
TARGET_FORMAT = "run.sink_unused.target_format"
LARGE_TEXT = "run.sink_unused.large_text"
CLOUD = "run.sink_unused.cloud"
# The order is the order `sink_unused_reason` checks them in.
SINK_UNUSED_CODES = (VAULT, POST_SCAN, TARGET_FORMAT, LARGE_TEXT, CLOUD)


class _Result(Protocol):
    """The part of the engine's result `record_rows` reads."""

    @property
    def outputs(self) -> Mapping[str, Sized]: ...


def sink_unused_reason(ctx: RunContext) -> str | None:
    """The first reason this run does not pass the sink, or None when it does."""
    from decoy_engine.config import post_scan_gate_applies

    config = ctx.config_dict
    checked = _keys_checked(ctx)
    if ctx.vault_writer is not None:
        return VAULT
    # With a sink the engine reads nothing back, so the post-scan gate would withhold a clean
    # run, except for a linked job whose keys it can check as they are written.
    if post_scan_gate_applies(config) and not ctx.chunked and not checked:
        return POST_SCAN
    if any(i.code == _STREAMING_UNSUPPORTED for i in target_format_issues(config, chunked=True)):
        return TARGET_FORMAT
    # `--chunked` writes each chunk's own type, as it always did, so the large-text rule (which
    # keeps a plain sink run's schema equal to its no-sink twin) has nothing to protect there.
    # Nor has it for a checked linked job: its only `large_string` columns are hashed ones, which
    # are written as `string` either way.
    if not ctx.chunked and not checked and _large_text_parquet(ctx):
        return LARGE_TEXT
    targets = config.get("targets")
    if isinstance(targets, dict) and any(
        isinstance(e, dict) and e.get("type") in CLOUD_ENDPOINT_TYPES for e in targets.values()
    ):
        return CLOUD
    return None


def _keys_checked(ctx: RunContext) -> bool:
    """Whether this run writes linked tables to the sink and has their keys checked there.

    The one admission: the sink decision, the run's request and the plan's request all read it.
    `--chunked` streams linked tables unchecked, and a `--sample` preview holds its tables."""
    if ctx.chunked or ctx.sample is not None:
        return False
    from decoy_engine.config import written_keys_admitted

    return written_keys_admitted(
        ctx.config_dict,
        ctx.sources,
        post_validation=ctx.post_validation,
        fidelity_report=ctx.fidelity,
    )


def planning_sink(ctx: RunContext) -> TargetSink | None:
    """The stand-in a planner gets exactly when the run would pass its sink, asking for the same
    key check the run's sink would."""
    if sink_unused_reason(ctx) is not None:
        return None
    return TargetSink.for_planning(check_keys=_keys_checked(ctx))


def _large_text_parquet(ctx: RunContext) -> bool:
    """A Parquet target fed by a lazy Parquet source with a `large_string` column.

    Without a sink the engine narrows such a column to `string` when every chunk fits; a sink
    receives `large_string` on every chunk and the Parquet writer fixes its schema on the first,
    so the delivered schema would change. The schema read is the source's footer, no data row.
    """
    import pyarrow as pa

    targets = ctx.config_dict.get("targets")
    if not isinstance(targets, dict):
        return False
    for table, entry in targets.items():
        source = ctx.sources.get(table)
        if source is None or isinstance(source, pa.Table):
            continue
        if declared_file_path(entry) is None:
            continue
        if resolve_target_format(table, entry) != "parquet":
            continue
        if any(pa.types.is_large_string(f.type) for f in source.schema):
            return True
    return False


def open_target_sink(ctx: RunContext) -> TargetSink | None:
    """Decide, record the decision on the context, and build the sink when it is passed."""
    reason = sink_unused_reason(ctx)
    ctx._sink_fact = "used" if reason is None else reason
    if reason is not None:
        return None
    assert ctx.layout is not None

    def retained() -> None:
        from decoy.cli.run._deliver import note_cleanup

        note_cleanup(ctx)  # the spill arena could not be removed: the one cleanup warning

    ctx._target_sink = TargetSink(
        ctx._sink,
        ctx.config_dict,
        ctx.layout,
        ctx._published,
        retained,
        chunked=ctx.chunked,
        observe=unmasked_counter(ctx).observe,
        check_keys=_keys_checked(ctx),
    )
    return ctx._target_sink


def record_rows(ctx: RunContext, result: _Result, target: TargetSink | None) -> None:
    """Fill the per-table records and row counts the tail reports.

    A sink run reads the sink's counts (a streamed table has no output); any other run reads the
    outputs. Paths come from the delivery sink, else the publication ledger.
    """
    if target is not None:
        ctx._sink_rows = counts = target.rows_written()
    else:
        counts = {name: len(tbl) for name, tbl in result.outputs.items()}
        for name, table in result.outputs.items():
            unmasked_counter(ctx).observe(name, table)
    ctx._table_records = table_records(counts, ctx._sink.final_paths() or ctx._published)
    ctx._ev_row_counts = counts
    ctx._notify_row_count = sum(counts.values())
