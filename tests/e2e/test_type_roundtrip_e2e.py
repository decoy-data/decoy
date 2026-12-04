"""TYPE-ROUNDTRIP S3b: `shuffle` and `redact` keep exact types through `decoy run`.

Engine 0.28.8 turned an `int64` column with a null into `double` through `shuffle` (losing
9007199254740993) and wrote `double` or `0.0` for a non-string `redact_with` such as `0`.
Each test pins an exact Arrow type and exact values, so the old engine fails it.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

# `shuffle` is keyed; it needs an admitted mask secret (see tests/keyed_secret.py).
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

BIG = 9007199254740993  # 2**53 + 1: not representable as a double


def _config(
    tmp_path: Path,
    table: pa.Table,
    columns: list[dict],
    *,
    tgt_fmt: str = "parquet",
    name: str = "t",
) -> Path:
    src = tmp_path / f"{name}_src.parquet"
    pq.write_table(table, src)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": file_source(src, "parquet")},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {
            "t": {"type": "file", "format": tgt_fmt, "path": str(tmp_path / f"{name}.{tgt_fmt}")}
        },
    }
    path = tmp_path / f"{name}.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _run(cfg: Path, *extra: str) -> None:
    result = runner.invoke(app, ["run", str(cfg), *extra])
    assert result.exit_code == 0, result.output


def _out(tmp_path: Path, name: str = "t", fmt: str = "parquet") -> Path:
    return tmp_path / f"{name}.{fmt}"


def _redact_cols(value: object, col: str = "c") -> list[dict]:
    return [
        {"name": col, "strategy": "redact", "provider_config": {"redact_with": value}},
    ]


def _int_table() -> pa.Table:
    return pa.table({"c": pa.array([5, None, 7], pa.int64())})


class TestShuffleKeepsExactInt64:
    def test_at_s3_1_shuffle_keeps_int64_and_the_large_value(self, tmp_path: Path) -> None:
        table = pa.table(
            {
                "id": pa.array([0, 1, 2, 3], pa.int64()),
                "n": pa.array([BIG, None, 1, 2], pa.int64()),
            }
        )
        cfg = _config(
            tmp_path,
            table,
            [
                {"name": "id", "strategy": "passthrough"},
                {"name": "n", "strategy": "shuffle"},
            ],
        )
        _run(cfg)
        out = pq.read_table(_out(tmp_path))
        assert out.schema.field("n").type == pa.int64()
        values = out.column("n").to_pylist()
        assert sorted(v for v in values if v is not None) == [1, 2, BIG]
        assert values.count(None) == 1


class TestRedactLiteralType:
    def test_at_s3_2_parquet_target_keeps_int64_and_nulls(self, tmp_path: Path) -> None:
        _run(_config(tmp_path, _int_table(), _redact_cols(0)))
        out = pq.read_table(_out(tmp_path))
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [0, None, 0]

    def test_at_s3_2_csv_target_writes_exact_integers(self, tmp_path: Path) -> None:
        _run(_config(tmp_path, _int_table(), _redact_cols(0), tgt_fmt="csv"))
        rows = pd.read_csv(_out(tmp_path, fmt="csv"), dtype=str, keep_default_na=False)
        assert rows["c"].tolist() == ["0", "", "0"]

    def test_at_s3_3_chunked_run_matches_the_plain_run(self, tmp_path: Path) -> None:
        table = pa.table({"s": pa.array(["a", "b", None, "c"], pa.string())})
        outs = {}
        for label, extra in (("plain", ()), ("chunked", ("--chunked", "--chunk-size", "2"))):
            run_dir = tmp_path / label
            run_dir.mkdir()
            _run(_config(run_dir, table, _redact_cols(0, "s")), *extra)
            outs[label] = pq.read_table(_out(run_dir))
        for label, out in outs.items():
            assert out.schema.field("s").type == pa.int64(), label
            assert out.column("s").to_pylist() == [0, 0, None, 0], label
        assert outs["plain"].equals(outs["chunked"])

    def test_at_s3_4_derived_reads_the_redacted_value(self, tmp_path: Path) -> None:
        columns = [
            *_redact_cols(0),
            {
                "name": "d",
                "strategy": "derived",
                "provider_config": {
                    "expression": 'concat(c, "!")',
                    "null_propagation": "explicit_null",
                },
            },
        ]
        _run(_config(tmp_path, _int_table(), columns))
        out = pq.read_table(_out(tmp_path))
        assert out.column("d").to_pylist() == ["0!", None, "0!"]


class TestStringCasesUnchanged:
    """Guard: string columns behave as they did on engine 0.28.8."""

    def test_at_s3_5_string_shuffle_and_redact(self, tmp_path: Path) -> None:
        table = pa.table(
            {
                "a": pa.array(["x", "y", None, "z"], pa.string()),
                "b": pa.array(["p", None, "q", "r"], pa.string()),
            }
        )
        columns = [
            {"name": "a", "strategy": "shuffle"},
            {"name": "b", "strategy": "redact", "provider_config": {"redact_with": "X"}},
        ]
        _run(_config(tmp_path, table, columns))
        out = pq.read_table(_out(tmp_path))
        assert out.schema.field("a").type == pa.string()
        assert out.schema.field("b").type == pa.string()
        assert out.column("a").to_pylist() == PINNED_STRING_SHUFFLE
        assert out.column("b").to_pylist() == PINNED_STRING_REDACT


# Guard: seed 42 and the test mask secret fix the whole output, so any change to a string
# column's order, values or null position means an engine change this slice did not plan.
PINNED_STRING_SHUFFLE: list[str | None] = ["z", "y", None, "x"]
# Observed on engine 0.28.8 and unchanged on 0.28.10: a string redact keeps the null.
PINNED_STRING_REDACT: list[str | None] = ["X", None, "X", "X"]
