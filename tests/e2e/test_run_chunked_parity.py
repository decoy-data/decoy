"""Plain run against `--chunked` run: same Parquet types and values, same CSV bytes.

Needs an engine with nullable-integer exactness (decoy-engine 0.28.5, #770).
Before that, the plain run widened nullable integers to float64, so a
Parquet source with `None` in an int64 column came out as `double`.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

_BIG = 2**53 + 1  # first int64 a float64 cannot hold


def _fixture_f() -> pa.Table:
    """Nullable int64/uint64/date32 passthrough, hashed email; 9 rows."""
    n = [10, 20, 30, _BIG, None, 60, None, None, None]
    u = [1, 2**63 + 5, 2**64 - 1, 7, None, 9, None, None, None]
    d = [19000 + i if i < 4 else None for i in range(9)]
    email = [f"user{i}@example.com" if i < 6 else None for i in range(9)]
    return pa.table(
        {
            "id": pa.array(range(9), pa.int64()),
            "n": pa.array(n, pa.int64()),
            "u": pa.array(u, pa.uint64()),
            "d": pa.array(d, pa.date32()),
            "email": pa.array(email, pa.string()),
        }
    )


def _fixture_m() -> pa.Table:
    """Type matrix: one passthrough column per Arrow type, plus hashed email."""
    required = pa.field("req", pa.int64(), nullable=False)
    rows = 9
    return pa.table(
        {
            "i8": pa.array([1, -2, None] * 3, pa.int8()),
            "u16": pa.array([None, 65535, 3] * 3, pa.uint16()),
            "u64": pa.array([2**64 - 1, None, 5] * 3, pa.uint64()),
            "dec": pa.array([Decimal("1.25"), None, Decimal("3.50")] * 3, pa.decimal128(12, 2)),
            "dec256": pa.array([Decimal("1.25"), None, Decimal("3.50")] * 3, pa.decimal256(40, 2)),
            "dict": pa.array(["a", "b", None] * 3).dictionary_encode(),
            "ts": pa.array(
                [
                    datetime(2024, 1, 1, tzinfo=timezone.utc),
                    None,
                    datetime(2025, 6, 1, tzinfo=timezone.utc),
                ]
                * 3,
                pa.timestamp("us", tz="UTC"),
            ),
            "req": pa.array(range(rows), pa.int64()),
            "f": pa.array([1.5, float("nan"), None] * 3, pa.float64()),
            "email": pa.array([f"user{i}@example.com" for i in range(rows)], pa.string()),
        },
        schema=pa.schema(
            [
                pa.field("i8", pa.int8()),
                pa.field("u16", pa.uint16()),
                pa.field("u64", pa.uint64()),
                pa.field("dec", pa.decimal128(12, 2)),
                pa.field("dec256", pa.decimal256(40, 2)),
                pa.field("dict", pa.dictionary(pa.int32(), pa.string())),
                pa.field("ts", pa.timestamp("us", tz="UTC")),
                required,
                pa.field("f", pa.float64()),
                pa.field("email", pa.string()),
            ]
        ),
    )


def _config(tmp_path: Path, table: pa.Table, tgt_fmt: str, out_name: str) -> tuple[Path, Path]:
    src = tmp_path / "in.parquet"
    pq.write_table(table, src)
    out = tmp_path / f"{out_name}.{tgt_fmt}"
    columns = [
        {"name": "email", "strategy": "hash", "namespace": "email_ns"}
        if name == "email"
        else {"name": name, "strategy": "passthrough"}
        for name in table.column_names
    ]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": file_source(src, "parquet")},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": tgt_fmt, "path": str(out)}},
    }
    p = tmp_path / f"{out_name}.yaml"
    p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return p, out


def _run(cfg: Path, *extra: str) -> None:
    result = runner.invoke(app, ["run", str(cfg), *extra])
    assert result.exit_code == 0, result.output


def _same_values(a: pa.Table, b: pa.Table) -> bool:
    # NaN != NaN in Python, so compare through repr.
    return repr(a.to_pydict()) == repr(b.to_pydict())


@pytest.mark.parametrize("fixture", [_fixture_f, _fixture_m], ids=["F", "M"])
@pytest.mark.parametrize("chunk_size", [3, 4])
def test_parquet_target_types_and_values_match(
    tmp_path: Path, fixture: object, chunk_size: int
) -> None:
    table = fixture()  # type: ignore[operator]
    cfg_p, out_p = _config(tmp_path, table, "parquet", "plain")
    _run(cfg_p)
    cfg_c, out_c = _config(tmp_path, table, "parquet", "chunked")
    _run(cfg_c, "--chunked", "--chunk-size", str(chunk_size))
    plain, chunked = pq.read_table(out_p), pq.read_table(out_c)
    assert plain.schema == chunked.schema
    assert _same_values(plain, chunked)


@pytest.mark.parametrize("fixture", [_fixture_f, _fixture_m], ids=["F", "M"])
def test_csv_target_bytes_match(tmp_path: Path, fixture: object) -> None:
    table = fixture()  # type: ignore[operator]
    cfg_p, out_p = _config(tmp_path, table, "csv", "plain")
    _run(cfg_p)
    cfg_c, out_c = _config(tmp_path, table, "csv", "chunked")
    _run(cfg_c, "--chunked", "--chunk-size", "3")
    assert out_p.read_bytes() == out_c.read_bytes()


def test_plain_run_keeps_nullable_integers_exact(tmp_path: Path) -> None:
    """AT-R1: no float64 widening on the plain run."""
    table = _fixture_f()
    cfg, out = _config(tmp_path, table, "parquet", "plain")
    _run(cfg)
    got = pq.read_table(out)
    assert got.schema.field("n").type == pa.int64()
    assert got.schema.field("u").type == pa.uint64()
    assert got.column("n").to_pylist() == table.column("n").to_pylist()
    assert got.column("u").to_pylist() == table.column("u").to_pylist()

    cfg_csv, out_csv = _config(tmp_path, table, "csv", "plain_csv")
    _run(cfg_csv)
    with out_csv.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[3]["n"] == "9007199254740993"
    assert rows[1]["u"] == "9223372036854775813"
    assert rows[2]["u"] == "18446744073709551615"
