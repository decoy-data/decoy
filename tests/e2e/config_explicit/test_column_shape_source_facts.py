"""COLUMN-SHAPE-RULE C1a: the CLI compiles with the footer schema of each local Parquet source.

Every CLI compile used to pass no source schema, so a float64 Parquet column under `bucketize`
and a date32 column under `date_shift` were refused as if they were text. These tests run the
real commands on real Parquet and CSV files and compare `validate`, `validate compile`, `run`
and `run --chunked`, which must give one verdict for one config. Two refusals stay pinned until
the engine takes the caller's facts for a chunked run (C1d): a second Parquet table, and a
Parquet file with no row, under `--chunked`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import file_source
from tests.engine_capability import checks_source_types
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

REQUIRED = "column_shape_required"
MISMATCH = "column_shape_mismatch"
BUCKET: dict[str, Any] = {
    "strategy": "bucketize",
    "provider_config": {"width": 100, "format": "lower"},
}
DATE_SHIFT: dict[str, Any] = {
    "strategy": "date_shift",
    "namespace": "d_ns",
    "provider_config": {"min_days": -30, "max_days": 30},
}
BALANCES = [123.4, 250.0, 99.9, 1050.5, 7.0]
DATES = [dt.date(2021, 3, 4), dt.date(2020, 11, 30), dt.date(2019, 7, 15)]


def _parquet(path: Path, columns: dict[str, pa.Array]) -> Path:
    pq.write_table(pa.table(columns), path)
    return path


def _id_col(rows: int) -> pa.Array:
    return pa.array(range(rows), pa.int64())


def _config(
    tmp_path: Path,
    tables: dict[str, tuple[Path, str, list[dict[str, Any]]]],
    **extra: object,
) -> Path:
    """One config: each table is (source path, source format, columns)."""
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 5, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {n: file_source(p, fmt) for n, (p, fmt, _c) in tables.items()},
        "tables": [{"name": n, "columns": cols} for n, (_p, _f, cols) in tables.items()],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"out_{n}.parquet")}
            for n in tables
        },
        **extra,
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _balance_config(tmp_path: Path, column: pa.Array, fmt: str = "parquet") -> Path:
    path = _parquet(tmp_path / "t.parquet", {"id": _id_col(len(column)), "balance": column})
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    return _config(tmp_path, {"t": (path, fmt, cols)})


def _out(tmp_path: Path, table: str = "t") -> pa.Table:
    return pq.read_table(tmp_path / f"out_{table}.parquet")


def _code(result: Result) -> str | None:
    """The first refusal code of a `--json` result, whichever command printed it."""
    try:
        doc = json.loads(result.stdout)
    except ValueError:
        return None
    if isinstance(doc.get("messages"), list) and doc["messages"]:
        return doc["messages"][0].get("code")
    reason = doc.get("reason")
    if isinstance(reason, dict) and "code" in reason:
        return reason["code"]
    return doc.get("code")


def _verdicts(cfg: Path) -> dict[str, tuple[int, str | None]]:
    """(exit code, first code) of the four commands on one config."""
    argv = {
        "validate": ["validate", str(cfg), "--json"],
        "validate compile": ["validate", "compile", str(cfg), "--json"],
        "run": ["run", str(cfg), "--json"],
        "run --chunked": ["run", str(cfg), "--chunked", "--json"],
    }
    out = {}
    for name, args in argv.items():
        result = runner.invoke(app, args)
        out[name] = (result.exit_code, _code(result))
    return out


# AT-1


def test_bucketize_on_float_parquet_runs(tmp_path: Path) -> None:
    cfg = _balance_config(tmp_path, pa.array(BALANCES, pa.float64()))
    result = runner.invoke(app, ["run", str(cfg), "--json"])
    assert result.exit_code == 0, result.output
    got = _out(tmp_path).to_pydict()
    assert [float(v) for v in got["balance"]] == [100.0, 200.0, 0.0, 1000.0, 0.0]


# AT-2


def test_bucketize_on_float_parquet_runs_chunked(tmp_path: Path) -> None:
    cfg = _balance_config(tmp_path, pa.array(BALANCES, pa.float64()))
    result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "2", "--json"])
    assert result.exit_code == 0, result.output
    got = _out(tmp_path).to_pydict()
    assert [float(v) for v in got["balance"]] == [100.0, 200.0, 0.0, 1000.0, 0.0]


# AT-3


@pytest.mark.parametrize("flags", [[], ["--chunked", "--chunk-size", "2"]])
def test_date_shift_on_date32_parquet_needs_no_declaration(
    tmp_path: Path, flags: list[str]
) -> None:
    src = _parquet(tmp_path / "t.parquet", {"id": _id_col(3), "born": pa.array(DATES, pa.date32())})
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "born", **DATE_SHIFT}]
    cfg = _config(tmp_path, {"t": (src, "parquet", cols)})
    result = runner.invoke(app, ["run", str(cfg), *flags, "--json"])
    assert result.exit_code == 0, result.output
    out = _out(tmp_path)
    assert out.schema.field("born").type == pa.date32()
    for before, after in zip(DATES, out.column("born").to_pylist(), strict=True):
        assert abs((after - before).days) <= 30


# AT-4


def _subset_config(tmp_path: Path) -> Path:
    parents = _parquet(tmp_path / "customers.parquet", {"id": _id_col(20)})
    children = _parquet(
        tmp_path / "orders.parquet",
        {
            "id": _id_col(40),
            "customer_id": pa.array([(i % 20) for i in range(40)], pa.int64()),
            "amount": pa.array([float(i) * 10.5 for i in range(40)], pa.float64()),
        },
    )
    hashed = {"strategy": "hash", "namespace": "customer_identity"}
    tables = {
        "customers": (parents, "parquet", [{"name": "id", **hashed}]),
        "orders": (
            children,
            "parquet",
            [
                {"name": "id", "strategy": "passthrough"},
                {"name": "customer_id", **hashed},
                {"name": "amount", **BUCKET},
            ],
        ),
    }
    return _config(
        tmp_path,
        tables,
        relationships=[
            {
                "parent": {"table": "customers", "columns": ["id"]},
                "children": [{"table": "orders", "columns": ["customer_id"]}],
                "orphan_policy": "preserve",
                "namespace": "customer_identity",
            }
        ],
        subset={
            "seeds": [
                {"table": "customers", "mode": "sample", "key_columns": ["id"], "fraction": 0.5}
            ]
        },
    )


def _case_float(p: Path) -> Path:
    return _balance_config(p, pa.array(BALANCES, pa.float64()))


def _case_date(p: Path) -> Path:
    src = _parquet(p / "t.parquet", {"id": _id_col(3), "born": pa.array(DATES, pa.date32())})
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "born", **DATE_SHIFT}]
    return _config(p, {"t": (src, "parquet", cols)})


def _case_int(p: Path) -> Path:
    return _balance_config(p, pa.array([1, 250, 99], pa.int64()))


def _case_string(p: Path) -> Path:
    return _balance_config(p, pa.array(["1.5", "20", "3"], pa.string()))


def _case_decimal(p: Path) -> Path:
    return _balance_config(p, pa.array([Decimal("1.25"), Decimal("2.50")], pa.decimal128(20, 2)))


def _case_csv(p: Path) -> Path:
    csv = p / "t.csv"
    csv.write_text("id,balance\n1,1.5\n2,20\n", encoding="utf-8")
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    return _config(p, {"t": (csv, "csv", cols)})


def _case_missing(p: Path) -> Path:
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    return _config(p, {"t": (p / "absent.parquet", "parquet", cols)})


PASS = (0, None)
SUBSET_CHUNKED = (1, "subset_run_unsupported")
# case -> (builder, the four verdicts in `_verdicts` order, as (exit code, first code)).
CASES: dict[str, tuple[Any, list[tuple[int, str | None]]]] = {
    "float64 bucketize": (_case_float, [PASS] * 4),
    "date32 date_shift": (_case_date, [PASS] * 4),
    "int64 bucketize": (_case_int, [PASS] * 4),
    "string bucketize": (_case_string, [(1, REQUIRED)] * 4),
    "decimal(20,2) bucketize": (_case_decimal, [(1, MISMATCH)] * 4),
    "csv bucketize": (_case_csv, [(1, REQUIRED)] * 4),
    "missing parquet": (_case_missing, [(1, REQUIRED)] * 4),
    # The facts come from the run config that the subset split returns, so the child table's
    # float column compiles. `--chunked` refuses a `subset:` block before any compile.
    "float64 bucketize under subset": (_subset_config, [PASS, PASS, PASS, SUBSET_CHUNKED]),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_validate_and_run_agree(case: str, tmp_path: Path) -> None:
    build, expected = CASES[case]
    assert list(_verdicts(build(tmp_path)).values()) == expected


# AT-5


def test_csv_bucketize_without_declaration_is_refused(tmp_path: Path) -> None:
    """A CSV cell is untyped on every reader, so the typed-source rule never reaches it."""
    assert list(_verdicts(_case_csv(tmp_path)).values()) == [(1, REQUIRED)] * 4


# AT-6


def _two_table_config(tmp_path: Path) -> Path:
    tables = {}
    for name in ("a", "b"):
        src = _parquet(
            tmp_path / f"{name}.parquet",
            {"id": _id_col(3), "balance": pa.array([1.5, 250.0, 99.0], pa.float64())},
        )
        cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
        tables[name] = (src, "parquet", cols)
    return _config(tmp_path, tables)


def test_validate_reads_no_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.cli.gate._layers import run_static_gate

    cfg = _two_table_config(tmp_path)
    opened: list[str] = []
    closed: list[int] = []
    real_init = pq.ParquetFile.__init__
    real_close = pq.ParquetFile.close

    def counting_init(self: object, source: object, *args: object, **kwargs: object) -> None:
        opened.append(Path(str(source)).name)
        real_init(self, source, *args, **kwargs)

    def counting_close(self: object, *args: object, **kwargs: object) -> None:
        closed.append(1)
        real_close(self, *args, **kwargs)

    def forbid(name: str) -> Callable[..., NoReturn]:
        def refuse(*args: object, **kwargs: object) -> NoReturn:
            raise AssertionError(f"{name} read a row")

        return refuse

    monkeypatch.setattr(pq.ParquetFile, "__init__", counting_init)
    monkeypatch.setattr(pq.ParquetFile, "close", counting_close)
    for member in ("read", "read_row_group", "read_row_groups", "iter_batches"):
        monkeypatch.setattr(pq.ParquetFile, member, forbid(member))
    monkeypatch.setattr(pq, "read_table", forbid("read_table"))

    assert runner.invoke(app, ["validate", "compile", str(cfg), "--json"]).exit_code == 0
    assert sorted(opened) == ["a.parquet", "b.parquet"]
    assert len(closed) == len(opened)  # every footer handle is closed, not left to the collector
    opened.clear()
    closed.clear()
    gate = run_static_gate(yaml.safe_load(cfg.read_text(encoding="utf-8")), cfg)
    assert gate.compile_findings == []
    assert sorted(opened) == ["a.parquet", "b.parquet"]
    assert len(closed) == len(opened)


# AT-7


def _unreadable(tmp_path: Path, kind: str) -> Path:
    path = tmp_path / "t.parquet"
    if kind == "directory":
        path.mkdir()
    elif kind == "random bytes":
        path.write_bytes(bytes(range(256)) * 8)
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    return _config(tmp_path, {"t": (path, "parquet", cols)})


# (exit code, codes of `validate --json`) recorded on origin/main before C1a.
UNREADABLE_GOLDEN: dict[str, tuple[int, list[str]]] = {
    "missing": (1, [REQUIRED, "source.t.exists"]),
    "directory": (1, [REQUIRED, "source.t.is_file"]),
    "random bytes": (1, [REQUIRED, "capacity_source_unprofilable"]),
}


@pytest.mark.parametrize("kind", ["missing", "directory", "random bytes"])
def test_missing_or_corrupt_parquet_keeps_todays_codes(kind: str, tmp_path: Path) -> None:
    cfg = _unreadable(tmp_path, kind)
    result = runner.invoke(app, ["validate", str(cfg), "--json"])
    codes = [m["code"] for m in json.loads(result.stdout)["messages"]]
    assert (result.exit_code, codes) == UNREADABLE_GOLDEN[kind]
    for text in (result.stdout, result.stderr):
        for word in ("magic", "Traceback", "pyarrow"):
            assert word not in text


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_an_idle_fifo_source_does_not_hang_the_command(tmp_path: Path) -> None:
    """The footer read opens regular files only; preflight reports the FIFO as it did before."""
    path = tmp_path / "t.parquet"
    os.mkfifo(path)
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    cfg = _config(tmp_path, {"t": (path, "parquet", cols)})
    done: list[Result] = []
    worker = threading.Thread(
        target=lambda: done.append(runner.invoke(app, ["validate", str(cfg), "--json"])),
        daemon=True,
    )
    worker.start()
    worker.join(timeout=30)
    assert not worker.is_alive(), "validate blocked on a FIFO source"
    codes = [m["code"] for m in json.loads(done[0].stdout)["messages"]]
    assert (done[0].exit_code, codes) == (1, [REQUIRED, "source.t.is_file"])


# AT-8


def test_file_changed_after_gate_is_refused_by_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine run profiles the file again, so a type the gate saw cannot be trusted."""
    import decoy.cli.run._prepare as prepare

    cfg = _balance_config(tmp_path, pa.array(BALANCES, pa.float64()))
    source = tmp_path / "t.parquet"
    seen = {"gate_returned": False, "swapped": False}
    real = prepare.check_before_run

    def gate_then_swap(*args: object, **kwargs: object) -> object:
        validated = real(*args, **kwargs)
        seen["gate_returned"] = True
        text = pa.array([str(v) for v in BALANCES], pa.string())
        _parquet(source, {"id": _id_col(len(BALANCES)), "balance": text})
        seen["swapped"] = True
        return validated

    monkeypatch.setattr(prepare, "check_before_run", gate_then_swap)
    result = runner.invoke(app, ["run", str(cfg), "--json"])
    assert seen == {"gate_returned": True, "swapped": True}
    assert result.exit_code == 1, result.output
    assert REQUIRED in result.output
    assert not (tmp_path / "out_t.parquet").exists()


# AT-9


def test_multi_table_chunked_runs_the_shape_rule_on_the_stream(tmp_path: Path) -> None:
    """Pinned as refused until `--chunked` took the strict stream (RUN-STREAM S2a): the engine now
    shapes each table before its first batch, so the run publishes both tables."""
    cfg = _two_table_config(tmp_path)
    assert runner.invoke(app, ["run", str(cfg), "--json"]).exit_code == 0
    chunked = runner.invoke(app, ["run", str(cfg), "--chunked", "--json"])
    assert chunked.exit_code == 0, chunked.output
    assert REQUIRED not in chunked.output


# AT-10


def test_duckdb_probe_skips_the_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The probe's `staged.parquet` is a placeholder name, never a file to read.

    A typed file of that name sits in the config folder. If the probe read it, the float column
    would pass and the run would go on to open the database."""
    db = tmp_path / "in.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE people AS SELECT 1 AS id, 2.5::DOUBLE AS balance")
    con.close()
    _parquet(
        tmp_path / "staged.parquet",
        {"id": _id_col(2), "balance": pa.array([1.5, 2.5], pa.float64())},
    )
    cols = [{"name": "id", "strategy": "passthrough"}, {"name": "balance", **BUCKET}]
    cfg = _config(tmp_path, {"people": (tmp_path / "unused.parquet", "parquet", cols)})
    connects: list[str] = []
    real_connect = duckdb.connect

    def spy(*args: object, **kwargs: object) -> object:
        connects.append("connect")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", spy)
    result = runner.invoke(app, ["run", str(cfg), "--duckdb-source", f"people={db}", "--json"])
    assert result.exit_code == 1, result.output
    assert REQUIRED in result.output
    assert connects == []


# AT-12


def test_bucketize_on_zero_row_float_parquet(tmp_path: Path) -> None:
    cfg = _balance_config(tmp_path, pa.array([], pa.float64()))
    plain = runner.invoke(app, ["run", str(cfg), "--json"])
    assert plain.exit_code == 0, plain.output
    out = _out(tmp_path)
    assert out.num_rows == 0
    assert out.column_names == ["id", "balance"]
    # Pinned as refused until `--chunked` took the strict stream (RUN-STREAM S2a): the stream is
    # handed the source schema, so a zero-row table needs no first batch to take a type from.
    chunked = runner.invoke(app, ["run", str(cfg), "--chunked", "--json"])
    assert chunked.exit_code == 0, chunked.output
    assert out.num_rows == 0


def test_a_file_named_like_the_staged_table_is_not_read(tmp_path: Path) -> None:
    """A `--duckdb-source` table has a placeholder until it is staged. A file beside the config
    with the same name says nothing about it."""
    _parquet(tmp_path / "staged.parquet", {"age": pa.array(["x"]), "note": pa.array(["y"])})
    db = tmp_path / "in.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(age, note)")
    cols = [
        {"name": "age", "strategy": "passthrough"},
        {"name": "note", "strategy": "redact", "when": "age == 1"},
    ]
    cfg = _config(tmp_path, {"t": (tmp_path / "staged.parquet", "parquet", cols)})
    result = runner.invoke(app, ["run", str(cfg), "--duckdb-source", f"t={db}", "--json"])
    assert result.exit_code == 0, _code(result)
    out = _out(tmp_path)
    assert out["age"].to_pylist() == [1, 2]
    assert out["note"].to_pylist()[0] != "a" and out["note"].to_pylist()[1] == "b"


@checks_source_types
def test_a_time_column_gets_no_advice_that_cannot_help(tmp_path: Path) -> None:
    """No literal matches a time, so neither quotes nor a declared type repair the condition."""
    path = _parquet(
        tmp_path / "t.parquet", {"t": pa.array([dt.time(1)], pa.time64("us")), "s": pa.array(["a"])}
    )
    cols = [
        {"name": "t", "strategy": "passthrough"},
        {"name": "s", "strategy": "redact", "when": "t != 'q'"},
    ]
    cfg = _config(tmp_path, {"t": (path, "parquet", cols)})
    result = runner.invoke(app, ["validate", str(cfg)])
    said = " ".join(result.output.split())
    assert result.exit_code != 0
    assert "when_literal_type_mismatch" in said and "It compares column 't'." in said
    assert "quotes" not in said and "as integer" not in said
