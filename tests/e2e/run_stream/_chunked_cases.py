"""The configs the S2-0 digest pin runs under `decoy run --chunked` (plan 17.5, 17.14, 17.15).

Each case builds its sources, config and targets under one root (`src/`, `out/`, `cfg.yaml`) and
returns the config path. The fixtures are written out here on purpose, not imported from
`tests/e2e/test_run_chunked*.py`: S2a edits those files, and a pin that follows its subject
cannot catch a change in it. The cases the plan lists as "exits 0 today" repeat the configs of
those two files; the rest are the extra shapes of 17.14 (C1, C2, C3, C5, C6) and 17.15.
"""

from __future__ import annotations

import gzip
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from tests.csv_sources import file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

DEFAULT_SIZES = (2, 3)
LATE_SIZE = 20_000
LATE_ROWS = 80_001
_BIG = 2**53 + 1

FPE_SSN: dict[str, Any] = {
    "name": "ssn",
    "strategy": "fpe",
    "namespace": "ssn_ns",
    "provider_config": {"charset": "digits"},
}
HASH_EMAIL: dict[str, Any] = {"name": "email", "strategy": "hash", "namespace": "email_ns"}
HASH_VISITS: dict[str, Any] = {"name": "visits", "strategy": "hash", "namespace": "visits_ns"}
_SCHEMA3 = pa.schema([("ssn", pa.string()), ("email", pa.string()), ("visits", pa.int64())])


@dataclass(frozen=True)
class Case:
    name: str
    build: Callable[[Path], Path]
    sizes: tuple[int, ...] = DEFAULT_SIZES


CASES: dict[str, Case] = {}


def case(name: str, sizes: tuple[int, ...] = DEFAULT_SIZES) -> Callable[[Callable], Callable]:
    def register(build: Callable[[Path], Path]) -> Callable[[Path], Path]:
        CASES[name] = Case(name, build, sizes)
        return build

    return register


def _fmt(file_name: str) -> str:
    return "parquet" if file_name.endswith(".parquet") else "csv"


def _write_config(
    root: Path,
    sources: dict[str, str],
    tables: list[dict[str, Any]],
    targets: dict[str, str],
    relationships: list[dict[str, Any]] | None = None,
) -> Path:
    """`sources` and `targets` map a table to a file name under `src/` and `out/`."""
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {
            t: file_source(root / "src" / f, _fmt(f.removesuffix(".gz")))
            for t, f in sources.items()
        },
        "tables": tables,
        "targets": {
            t: {"type": "file", "format": _fmt(f), "path": str(root / "out" / f)}
            for t, f in targets.items()
        },
    }
    if relationships:
        cfg["relationships"] = relationships
    path = root / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _dirs(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "out").mkdir()
    return root / "src"


def _frame(rows: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ssn": [f"{i:09d}" for i in range(rows)],
            "email": [f"user{i}@example.com" for i in range(rows)],
            "visits": list(range(rows)),
        }
    )


def _put_frame(path: Path, df: pd.DataFrame) -> None:
    if path.suffix == ".parquet":
        pq.write_table(pa.Table.from_pandas(df, schema=_SCHEMA3, preserve_index=False), path)
    else:
        df.to_csv(path, index=False)


def _one_table(root: Path, src: str, tgt: str, columns: list[dict[str, Any]]) -> Path:
    return _write_config(root, {"t": src}, [{"name": "t", "columns": columns}], {"t": tgt})


# --- test_run_chunked.py ----------------------------------------------------------------


def _csv_two_columns(root: Path, columns: list[dict[str, Any]]) -> Path:
    src = _dirs(root)
    _frame(24)[["ssn", "email"]].to_csv(src / "in.csv", index=False)
    return _one_table(root, "in.csv", "t.csv", columns)


@case("csv_fpe_hash")
def _csv_fpe_hash(root: Path) -> Path:
    return _csv_two_columns(root, [FPE_SSN, HASH_EMAIL])


@case("csv_faker_deterministic_pool")
def _csv_faker_pool(root: Path) -> Path:
    faker = {
        "name": "email",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "email_ns",
        "provider_config": {"pool_size": 25},
    }
    return _csv_two_columns(root, [faker, {"name": "ssn", "strategy": "hash", "namespace": "s"}])


@case("csv_faker_deterministic_no_pool")
def _csv_faker_no_pool(root: Path) -> Path:
    faker = {
        "name": "email",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "email_ns",
    }
    return _csv_two_columns(root, [faker, {"name": "ssn", "strategy": "passthrough"}])


# --- test_run_chunked_parquet.py: formats, nulls, empty ---------------------------------


def _three_columns(root: Path, src: str, tgt: str, rows: int = 20) -> Path:
    _put_frame(_dirs(root) / src, _frame(rows))
    return _one_table(root, src, tgt, [FPE_SSN, HASH_EMAIL, HASH_VISITS])


@case("pq_to_pq")
def _pq_to_pq(root: Path) -> Path:
    return _three_columns(root, "in.parquet", "t.parquet")


@case("csv_to_pq")
def _csv_to_pq(root: Path) -> Path:
    return _three_columns(root, "in.csv", "t.parquet")


@case("pq_to_csv")
def _pq_to_csv(root: Path) -> Path:
    return _three_columns(root, "in.parquet", "t.csv")


@case("pq_empty_to_pq")
def _pq_empty(root: Path) -> Path:
    return _three_columns(root, "in.parquet", "t.parquet", rows=0)


@case("pq_nulls")
def _pq_nulls(root: Path) -> Path:
    df = _frame(20)
    df.loc[3, "email"] = None
    df.to_parquet(_dirs(root) / "in.parquet", index=False)
    return _one_table(root, "in.parquet", "t.parquet", [FPE_SSN, HASH_EMAIL, HASH_VISITS])


@case("csv_header_only")
def _csv_header_only(root: Path) -> Path:
    (_dirs(root) / "in.csv").write_text("email\n", encoding="utf-8")
    return _one_table(root, "in.csv", "t.csv", [HASH_EMAIL])


# --- nested passthrough (CLI #387) ------------------------------------------------------

_NESTED_ROWS = {
    "email": ["a0@example.com", "a1@example.com", "a2@example.com"],
    "addr": [{"city": "c0", "zip": 0}, {"city": "c1", "zip": 1}, None],
    "tags": [["t0", "x"], ["t1", "x"], None],
    "attrs": [[("k", "v0")], [("k", "v1")], None],
}
_NESTED_SCHEMA = pa.schema(
    [
        ("email", pa.string()),
        ("addr", pa.struct([("city", pa.string()), ("zip", pa.int32())])),
        ("tags", pa.list_(pa.string())),
        ("attrs", pa.map_(pa.string(), pa.string())),
    ]
)


def _nested(root: Path, *, with_email: bool) -> Path:
    fields = [f for f in _NESTED_SCHEMA if with_email or f.name != "email"]
    table = pa.table({f.name: _NESTED_ROWS[f.name] for f in fields}, schema=pa.schema(fields))
    pq.write_table(table, _dirs(root) / "in.parquet")
    columns = [
        {"name": n, "strategy": "redact" if n == "email" else "passthrough"}
        for n in table.schema.names
    ]
    return _one_table(root, "in.parquet", "t.parquet", columns)


@case("nested_with_email")
def _nested_f(root: Path) -> Path:
    return _nested(root, with_email=True)


@case("nested_only")
def _nested_fn(root: Path) -> Path:
    return _nested(root, with_email=False)


# --- typed Parquet (nullable int, uint64, date, decimal; CLI #399) ----------------------


def _field(name: str, typ: pa.DataType, *, nullable: bool = True, fid: int | None = None):
    meta = {"PARQUET:field_id": str(fid)} if fid is not None else None
    return pa.field(name, typ, nullable=nullable, metadata=meta)


def _fixture_f() -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(9), pa.int64()),
            "n": pa.array([10, 20, 30, _BIG, None, 60, None, None, None], pa.int64()),
            "u": pa.array([1, 2**63 + 5, 2**64 - 1, 7, None, 9, None, None, None], pa.uint64()),
            "d": pa.array([date(2020, 1, 1 + i) for i in range(4)] + [None] * 5, pa.date32()),
            "email": pa.array([f"u{i}@example.com" for i in range(6)] + [None] * 3, pa.string()),
        }
    )


def _fixture_m() -> pa.Table:
    nul = [None, None, None]
    fields = [
        _field("i8", pa.int8(), fid=1),
        _field("u16", pa.uint16(), fid=2),
        _field("u64", pa.uint64(), fid=3),
        _field("d128", pa.decimal128(12, 2), fid=4),
        _field("d256", pa.decimal256(40, 2), fid=5),
        _field("dic", pa.dictionary(pa.int32(), pa.string()), fid=6),
        _field("ts", pa.timestamp("us", tz="UTC"), fid=7),
        _field("req", pa.int64(), nullable=False, fid=8),
        _field("f", pa.float64(), fid=9),
        _field("email", pa.string(), fid=10),
    ]
    stamp = datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc)
    cols = [
        pa.array([1, -2, 3, *nul], pa.int8()),
        pa.array([1, 65535, 3, *nul], pa.uint16()),
        pa.array([1, 2**63 + 5, 2**64 - 1, *nul], pa.uint64()),
        pa.array(
            [Decimal("1.25"), Decimal("3.50"), Decimal("9999999999.99"), *nul], pa.decimal128(12, 2)
        ),
        pa.array([Decimal("1.25"), Decimal("3.50"), Decimal("7.00"), *nul], pa.decimal256(40, 2)),
        pa.array(["a", "b", "a", *nul], pa.dictionary(pa.int32(), pa.string())),
        pa.array([stamp, stamp, stamp, *nul], pa.timestamp("us", tz="UTC")),
        pa.array(range(6), pa.int64()),
        pa.array([1.5, float("nan"), 2.5, *nul], pa.float64()),
        pa.array([f"m{i}@example.com" for i in range(3)] + nul, pa.string()),
    ]
    return pa.Table.from_arrays(cols, schema=pa.schema(fields))


def _typed(root: Path, table: pa.Table, tgt: str) -> Path:
    """Hash `email`, pass every other column through, and read `table` from Parquet."""
    pq.write_table(table, _dirs(root) / "in.parquet")
    columns = [
        {"name": col, "strategy": "hash", "namespace": f"{col}_ns"}
        if col == "email"
        else {"name": col, "strategy": "passthrough"}
        for col in table.column_names
    ]
    return _one_table(root, "in.parquet", tgt, columns)


@case("typed_f_pq")
def _typed_f_pq(root: Path) -> Path:
    return _typed(root, _fixture_f(), "t.parquet")


@case("typed_f_csv")
def _typed_f_csv(root: Path) -> Path:
    return _typed(root, _fixture_f(), "t.csv")


@case("typed_f_reversed_pq")
def _typed_f_reversed(root: Path) -> Path:
    """AT-C4: the first chunk is all null in the typed columns."""
    return _typed(root, _fixture_f().take(list(range(8, -1, -1))), "t.parquet")


@case("typed_m_pq")
def _typed_m_pq(root: Path) -> Path:
    return _typed(root, _fixture_m(), "t.parquet")


@case("typed_m_csv")
def _typed_m_csv(root: Path) -> Path:
    return _typed(root, _fixture_m(), "t.csv")


@case("all_null_masked_chunks")
def _all_null_masked(root: Path) -> Path:
    nul = [None, None]
    table = pa.table(
        {
            "h": pa.array(["a", "b", *nul], pa.string()),
            "t": pa.array(["abcdef", "ghijkl", *nul], pa.string()),
            "r": pa.array(["x", "y", *nul], pa.string()),
            "c": pa.array(["p", "q", *nul], pa.string()),
        }
    )
    pq.write_table(table, _dirs(root) / "in.parquet")
    columns = [
        {"name": "h", "strategy": "hash", "namespace": "h_ns"},
        {"name": "t", "strategy": "truncate", "provider_config": {"length": 3}},
        {"name": "r", "strategy": "redact"},
        {
            "name": "c",
            "strategy": "categorical",
            "deterministic": True,
            "namespace": "c_ns",
            "provider_config": {"categories": ["p", "q", "z"]},
        },
    ]
    return _one_table(root, "in.parquet", "t.parquet", columns)


@case("empty_required_column_pq")
def _empty_required(root: Path) -> Path:
    schema = pa.schema([_field("req", pa.int64(), nullable=False), _field("email", pa.string())])
    return _typed(root, schema.empty_table(), "t.parquet")


# --- values the pandas oracle cannot hold (engine 0.28.6 and 0.28.9) --------------------

_EMAILS4 = ["a@x.com", "b@x.com", "c@x.com", "d@x.com"]
_DATE_FIRST_DAY, _DATE_LAST_DAY = -719_162, 2_932_896


@case("time64_ns_passthrough")
def _time64(root: Path) -> Path:
    t = pa.array([1, 2, 3, 3_600_000_000_000 + 987654321], pa.time64("ns"))
    return _typed(root, pa.table({"t": t, "email": _EMAILS4}), "t.parquet")


@case("date_calendar_extremes")
def _date_extremes(root: Path) -> Path:
    t = pa.array([0, _DATE_FIRST_DAY, _DATE_LAST_DAY, 1], pa.date32())
    return _typed(root, pa.table({"t": t, "email": _EMAILS4}), "t.parquet")


def _late_time64() -> pa.Table:
    values = [i * 1000 if i < LATE_ROWS - 1 else 3_600_987_654_321 for i in range(LATE_ROWS)]
    return pa.table(
        {
            "t": pa.array(values, pa.time64("ns")),
            "email": [f"u{i}@x.com" for i in range(LATE_ROWS)],
        }
    )


@case("time64_ns_late_value", sizes=(LATE_SIZE,))
def _time64_late(root: Path) -> Path:
    return _typed(root, _late_time64(), "t.parquet")


# --- extra shapes of the plan (17.5, 17.14, 17.15) --------------------------------------


@case("csv_gz_source")
def _csv_gz(root: Path) -> Path:
    body = _frame(20)[["ssn", "email"]].to_csv(index=False).encode()
    (_dirs(root) / "in.csv.gz").write_bytes(gzip.compress(body, mtime=0))
    return _one_table(root, "in.csv.gz", "t.csv", [FPE_SSN, HASH_EMAIL])


@case("zero_byte_csv")
def _zero_byte_csv(root: Path) -> Path:
    (_dirs(root) / "in.csv").write_bytes(b"")
    return _one_table(root, "in.csv", "t.csv", [HASH_EMAIL])


@case("two_tables")
def _two_tables(root: Path) -> Path:
    src = _dirs(root)
    _frame(11)[["ssn", "email"]].to_csv(src / "a.csv", index=False)
    _put_frame(src / "b.parquet", _frame(7))
    tables = [
        {"name": "a", "columns": [FPE_SSN, HASH_EMAIL]},
        {"name": "b", "columns": [FPE_SSN, HASH_EMAIL, HASH_VISITS]},
    ]
    return _write_config(
        root, {"a": "a.csv", "b": "b.parquet"}, tables, {"a": "a.csv", "b": "b.parquet"}
    )


def _parent_child(root: Path, *, parent_target: bool) -> Path:
    """FK shape of 5.4: relationships, no integrity requested."""
    src = _dirs(root)
    ids = [f"k{i}" for i in range(9)]
    pq.write_table(pa.table({"id": ids}), src / "a.parquet")
    pq.write_table(pa.table({"id": ids, "a_id": ids}), src / "b.parquet")

    def hashed(name: str, ns: str) -> dict[str, Any]:
        # Chunked FK needs a declared dtype on both key columns (`chunked_fk_child_key_dtype_*`).
        return {"name": name, "strategy": "hash", "namespace": ns, "dtype": "string"}

    tables = [
        {"name": "a", "columns": [hashed("id", "na")]},
        {"name": "b", "columns": [hashed("id", "nb"), hashed("a_id", "na")]},
    ]
    rel = {
        "parent": {"table": "a", "columns": ["id"]},
        "children": [{"table": "b", "columns": ["a_id"]}],
        "orphan_policy": "remap",
        "namespace": "na",
    }
    targets = {"b": "b.csv"} | ({"a": "a.csv"} if parent_target else {})
    return _write_config(root, {"a": "a.parquet", "b": "b.parquet"}, tables, targets, [rel])


@case("relationship_no_integrity")
def _relationship(root: Path) -> Path:
    return _parent_child(root, parent_target=True)


@case("fk_child_targetless_parent")
def _targetless_parent(root: Path) -> Path:
    """17.15: the parent has no target; the child's key check needs its declarations."""
    return _parent_child(root, parent_target=False)


@case("large_string_passthrough")
def _large_string(root: Path) -> Path:
    """C2: short values in a `large_string` passthrough column; base narrows the width."""
    table = pa.table(
        {
            "note": pa.array([f"n{i}" for i in range(9)], pa.large_string()),
            "email": pa.array([f"u{i}@x.com" for i in range(9)], pa.string()),
        }
    )
    pq.write_table(table, _dirs(root) / "in.parquet")
    columns = [{"name": "note", "strategy": "passthrough"}, HASH_EMAIL]
    return _one_table(root, "in.parquet", "t.parquet", columns)


@case("empty_pq_pandas_metadata")
def _empty_pandas_metadata(root: Path) -> Path:
    """C3: an empty pandas-authored file carries `pandas` footer metadata through base."""
    df = pd.DataFrame({"email": pd.Series([], dtype="object")})
    schema = pa.schema([("email", pa.string())])
    pq.write_table(
        pa.Table.from_pandas(df, schema=schema, preserve_index=False), _dirs(root) / "in.parquet"
    )
    return _one_table(root, "in.parquet", "t.parquet", [HASH_EMAIL])


@case("empty_pq_to_csv_existing_target")
def _empty_to_existing_csv(root: Path) -> Path:
    """C1: base writes nothing for an empty Parquet source, so the old file stays as it is."""
    cfg = _three_columns(root, "in.parquet", "t.csv", rows=0)
    (root / "out" / "t.csv").write_bytes(b"keep,me\n1,2\n")
    return cfg


@case("fpe_join_group")
def _fpe_join_group(root: Path) -> Path:
    """C5: base calls `run_mask_chunked` and runs a join group the auto route would veto."""
    df = _frame(12)
    df["alt"] = df["ssn"]
    df[["ssn", "alt", "email"]].to_csv(_dirs(root) / "in.csv", index=False)
    group = {"charset": "digits", "fpe_join_group": "grp"}
    columns = [
        {"name": "ssn", "strategy": "fpe", "namespace": "ssn_ns", "provider_config": group},
        {"name": "alt", "strategy": "fpe", "namespace": "ssn_ns", "provider_config": group},
        HASH_EMAIL,
    ]
    return _one_table(root, "in.csv", "t.csv", columns)


@case("targetless_table_late_bad_value", sizes=(LATE_SIZE,))
def _targetless_late(root: Path) -> Path:
    """C6: a table with no target is skipped before masking; its late bad value is never read."""
    src = _dirs(root)
    _frame(10)[["ssn", "email"]].to_csv(src / "good.csv", index=False)
    pq.write_table(_late_time64(), src / "audit.parquet")
    audit = [
        {"name": "t", "strategy": "passthrough"},
        {"name": "email", "strategy": "hash", "namespace": "audit_ns", "when": "t != 'q'"},
    ]
    tables = [
        {"name": "good", "columns": [FPE_SSN, HASH_EMAIL]},
        {"name": "audit", "columns": audit},
    ]
    return _write_config(
        root, {"good": "good.csv", "audit": "audit.parquet"}, tables, {"good": "good.csv"}
    )


# --- C8: a Parquet decoder error ends the run with a coded refusal --------------------------

CORRUPT_ROW_GROUP_SIZE = 50_000


def corrupt_footer_table() -> pa.Table:
    return pa.Table.from_pandas(_frame(9), schema=_SCHEMA3, preserve_index=False)


def corrupt_row_group_table() -> pa.Table:
    """Ids start at 7,000,000 so no id string shows up in a run's output by chance."""
    n = 150_000
    return pa.table(
        {"id": [7_000_000 + i for i in range(n)], "email": [f"user{i}@x.com" for i in range(n)]}
    )


CORRUPT_SOURCES = {
    "corrupt_footer_pq": corrupt_footer_table,
    "corrupt_row_group_pq": corrupt_row_group_table,
}


@case("corrupt_footer_pq")
def _corrupt_footer(root: Path) -> Path:
    """The last row group is intact; the footer's metadata bytes are damaged."""
    src = _dirs(root)
    pq.write_table(corrupt_footer_table(), src / "in.parquet")
    raw = bytearray((src / "in.parquet").read_bytes())
    raw[-30:-8] = b"\xff" * 22
    (src / "in.parquet").write_bytes(bytes(raw))
    return _one_table(root, "in.parquet", "t.parquet", [FPE_SSN, HASH_EMAIL, HASH_VISITS])


@case("corrupt_row_group_pq", sizes=(CORRUPT_ROW_GROUP_SIZE,))
def _corrupt_row_group(root: Path) -> Path:
    """The second of three Snappy row groups is damaged, so the read fails after rows flowed."""
    src = _dirs(root)
    pq.write_table(
        corrupt_row_group_table(), src / "in.parquet", compression="snappy", row_group_size=50_000
    )
    meta = pq.ParquetFile(src / "in.parquet").metadata
    raw = bytearray((src / "in.parquet").read_bytes())
    col = meta.row_group(1).column(1)
    start = col.dictionary_page_offset or col.data_page_offset
    end = start + col.total_compressed_size
    raw[start + 20 : end - 20] = b"\xff" * (end - start - 40)
    (src / "in.parquet").write_bytes(bytes(raw))
    columns = [{"name": "id", "strategy": "passthrough"}, HASH_EMAIL]
    return _one_table(root, "in.parquet", "t.parquet", columns)
