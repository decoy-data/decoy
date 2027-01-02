"""`sink_unused_reason` is the one predicate that decides whether a run passes the sink.

Each cell builds the smallest context the predicate reads and names the code it must return.
The arms are checked in the order of the plan's table, so the overlap cells assert the first
applicable code.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy.cli.io import Ledger
from decoy.cli.run._sink_policy import (
    SINK_UNUSED_CODES,
    open_target_sink,
    record_rows,
    sink_unused_reason,
)


def _ctx(config: dict, **over) -> SimpleNamespace:
    base = {
        "vault_writer": None,
        "chunked": False,
        "sample": None,
        "post_validation": False,
        "fidelity": False,
        "config_dict": config,
        "sources": {},
        "layout": mock.Mock(),
        "_sink": mock.Mock(),
        "_published": Ledger(),
        "_sink_fact": None,
        "_unmasked": None,
        "_sink_rows": None,
        "_table_records": [],
        "_ev_row_counts": None,
        "_notify_row_count": None,
    }
    return SimpleNamespace(**{**base, **over})


def _targets(**paths: str) -> dict:
    return {
        "targets": {
            t: {"type": "file", "format": p.rsplit(".", 1)[-1], "path": p} for t, p in paths.items()
        }
    }


def _lazy(path: Path, schema: pa.Schema):
    from decoy_engine.profile import LazySource

    pq.write_table(pa.table({f.name: pa.array([], f.type) for f in schema}), path)
    return LazySource(path)


def test_a_plain_run_passes_the_sink() -> None:
    assert sink_unused_reason(_ctx(_targets(t="t.csv"))) is None


def test_vault_keeps_the_sink_out() -> None:
    assert sink_unused_reason(_ctx(_targets(t="t.csv"), vault_writer=object())) == (
        "run.sink_unused.vault"
    )


@pytest.mark.parametrize("chunked", [False, True])
def test_the_post_scan_arm_never_applies_to_chunked(chunked: bool) -> None:
    config = {**_targets(t="t.csv"), "post_scan": {"integrity": True}}
    expected = None if chunked else "run.sink_unused.post_scan"
    assert sink_unused_reason(_ctx(config, chunked=chunked)) == expected


def _linked_ctx(key_type: pa.DataType = pa.string(), **over) -> SimpleNamespace:
    """Parent `a` and child `b`, both keys hashed, as the predicate reads a job."""
    hashed = {"strategy": "hash", "namespace": "k"}
    config = {
        **_targets(a="a.csv", b="b.csv"),
        "tables": [
            {"name": "a", "columns": [{"name": "id", **hashed}]},
            {"name": "b", "columns": [{"name": "a_id", **hashed}]},
        ],
        "relationships": [
            {
                "parent": {"table": "a", "columns": ["id"]},
                "children": [{"table": "b", "columns": ["a_id"]}],
            }
        ],
    }
    sources = {
        "a": pa.table({"id": pa.array([], key_type)}),
        "b": pa.table({"a_id": pa.array([], key_type)}),
    }
    return _ctx(config, sources=sources, **over)


def test_a_linked_job_the_engine_can_check_passes_the_sink_and_asks() -> None:
    ctx = _linked_ctx()
    assert sink_unused_reason(ctx) is None
    sink = open_target_sink(ctx)
    assert sink is not None and sink.gate_checks_written_keys is True


@pytest.mark.parametrize(
    "ctx",
    [
        _linked_ctx(pa.float64()),
        _linked_ctx(post_validation=True),
        _linked_ctx(fidelity=True),
        _linked_ctx(sample=10),
    ],
    ids=["float_keys", "check_output", "fidelity", "sample"],
)
def test_a_linked_job_outside_the_check_keeps_the_sink_out(ctx: SimpleNamespace) -> None:
    assert sink_unused_reason(ctx) == "run.sink_unused.post_scan"


@pytest.mark.parametrize("case", ["chunked_linked", "unlinked"])
def test_no_check_is_asked_for(case: str) -> None:
    ctx = _linked_ctx(chunked=True) if case == "chunked_linked" else _ctx(_targets(t="t.csv"))
    sink = open_target_sink(ctx)
    assert sink is not None and sink.gate_checks_written_keys is False


def test_an_unsupported_streaming_format_keeps_the_sink_out() -> None:
    config = {"targets": {"t": {"type": "file", "format": "fixed_width", "path": "t.txt"}}}
    assert sink_unused_reason(_ctx(config)) == "run.sink_unused.target_format"


def test_a_cloud_target_is_named_even_though_the_gate_refuses_it_first() -> None:
    config = {"targets": {"t": {"type": "s3", "bucket": "b", "key": "k"}}}
    assert sink_unused_reason(_ctx(config)) == "run.sink_unused.cloud"


@pytest.mark.parametrize(
    ("target", "expected"),
    [("t.parquet", "run.sink_unused.large_text"), ("t.csv", None)],
    ids=["parquet_target", "csv_target"],
)
def test_a_large_string_parquet_source_keeps_the_sink_out_of_a_parquet_target(
    tmp_path: Path, target: str, expected: str | None
) -> None:
    source = _lazy(tmp_path / "s.parquet", pa.schema([("c", pa.large_string())]))
    ctx = _ctx(_targets(t=target), sources={"t": source})
    assert sink_unused_reason(ctx) == expected


@pytest.mark.parametrize("entry_type", [None, "file"], ids=["type_null", "type_file"])
def test_the_large_text_arm_reads_the_one_file_target_rule(tmp_path: Path, entry_type) -> None:
    source = _lazy(tmp_path / "s.parquet", pa.schema([("c", pa.large_string())]))
    entry = {"type": entry_type, "format": "parquet", "path": "t.parquet"}
    ctx = _ctx({"targets": {"t": entry}}, sources={"t": source})
    assert sink_unused_reason(ctx) == "run.sink_unused.large_text"


def test_a_plain_string_parquet_source_passes(tmp_path: Path) -> None:
    source = _lazy(tmp_path / "s.parquet", pa.schema([("c", pa.string())]))
    assert sink_unused_reason(_ctx(_targets(t="t.parquet"), sources={"t": source})) is None


@pytest.mark.parametrize(
    ("config", "extra", "expected"),
    [
        (
            {
                "targets": {"t": {"type": "file", "format": "fixed_width", "path": "t.txt"}},
                "post_scan": {"integrity": True},
            },
            {},
            "run.sink_unused.post_scan",
        ),
        (
            {"targets": {"t": {"type": "file", "format": "fixed_width", "path": "t.txt"}}},
            {"vault_writer": object()},
            "run.sink_unused.vault",
        ),
        (
            {"targets": {"t": {"type": "s3"}}, "post_scan": {"integrity": True}},
            {},
            "run.sink_unused.post_scan",
        ),
    ],
    ids=["post_scan_over_format", "vault_over_format", "post_scan_over_cloud"],
)
def test_the_first_applicable_arm_wins(config: dict, extra: dict, expected: str) -> None:
    assert sink_unused_reason(_ctx(config, **extra)) == expected


def _two_tables(tmp_path: Path, second: dict, **extra) -> SimpleNamespace:
    """A large-text Parquet table `t` beside a second target that trips another arm."""
    source = _lazy(tmp_path / "s.parquet", pa.schema([("c", pa.large_string())]))
    first = {"type": "file", "format": "parquet", "path": "t.parquet"}
    config = {"targets": {"t": first, "u": second}}
    return _ctx(config, sources={"t": source}, **extra)


def test_vault_wins_over_post_scan() -> None:
    config = {**_targets(t="t.csv"), "post_scan": {"integrity": True}}
    assert sink_unused_reason(_ctx(config, vault_writer=object())) == "run.sink_unused.vault"


def test_target_format_wins_over_large_text(tmp_path: Path) -> None:
    second = {"type": "file", "format": "fixed_width", "path": "u.txt"}
    ctx = _two_tables(tmp_path, second)
    assert sink_unused_reason(ctx) == "run.sink_unused.target_format"


def test_large_text_wins_over_cloud(tmp_path: Path) -> None:
    ctx = _two_tables(tmp_path, {"type": "s3", "bucket": "b", "key": "k"})
    assert sink_unused_reason(ctx) == "run.sink_unused.large_text"


def test_every_code_the_predicate_can_return_is_registered() -> None:
    assert SINK_UNUSED_CODES == (
        "run.sink_unused.vault",
        "run.sink_unused.post_scan",
        "run.sink_unused.target_format",
        "run.sink_unused.large_text",
        "run.sink_unused.cloud",
    )


def test_open_target_sink_records_the_decision() -> None:

    used = _ctx(_targets(t="t.csv"))
    assert open_target_sink(used) is not None
    assert used._sink_fact == "used"
    skipped = _ctx(_targets(t="t.csv"), vault_writer=object())
    assert open_target_sink(skipped) is None
    assert skipped._sink_fact == "run.sink_unused.vault"


def test_record_rows_reads_the_sink_counts_on_a_sink_run() -> None:
    ctx = _ctx({})
    ctx._sink.final_paths.return_value = {"t": Path("/x/t.csv")}
    target = mock.Mock()
    target.rows_written.return_value = {"t": 3, "u": 2}
    record_rows(ctx, SimpleNamespace(outputs={}), target)
    assert ctx._sink_rows == {"t": 3, "u": 2}
    assert ctx._ev_row_counts == {"t": 3, "u": 2}
    assert ctx._notify_row_count == 5
    assert ctx._table_records == [
        {"name": "t", "rows": 3, "path": "/x/t.csv"},
        {"name": "u", "rows": 2, "path": None},
    ]


def test_record_rows_reads_the_outputs_when_no_sink_ran() -> None:
    ctx = _ctx({})
    ctx._sink.final_paths.return_value = {}
    outputs = {"t": pa.table({"a": [1, 2]})}
    record_rows(ctx, SimpleNamespace(outputs=outputs), None)
    assert ctx._sink_rows is None
    assert ctx._ev_row_counts == {"t": 2}
    assert ctx._notify_row_count == 2
