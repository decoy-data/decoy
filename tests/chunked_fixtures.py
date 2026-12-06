"""Source tables and pipeline configs of the `decoy run --chunked` tests.

The two chunked e2e files (`tests/e2e/test_run_chunked*.py`), the read-failure cells
(`tests/e2e/chunked_route/`) and the S2-0 digest pin (`tests/e2e/run_stream/`) build their
inputs here, so a change to a test body never changes what the pin runs. Every builder writes
its files flat under the directory it is given.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from tests.csv_sources import csv_source, file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

SOURCE_COLUMNS = ("ssn", "email")


def undeclared_passthrough(columns: list[dict]) -> list[dict]:
    """The engine refuses a source column the config does not list; list the rest as passthrough."""
    declared = {c["name"] for c in columns}
    return [{"name": n, "strategy": "passthrough"} for n in SOURCE_COLUMNS if n not in declared]


def csv_pipeline(tmp_path: Path, columns: list[dict], rows: int = 200) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame(
        {
            "ssn": [f"{i:09d}" for i in range(rows)],
            "email": [f"user{i}@example.com" for i in range(rows)],
        }
    ).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": csv_source(src)},
        "tables": [{"name": "accounts", "columns": [*columns, *undeclared_passthrough(columns)]}],
        "targets": {
            "accounts": {
                "type": "file",
                "format": "csv",
                "path": str(tmp_path / "out.csv"),
            }
        },
    }
    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return p


SAFE_COLUMNS = [
    {
        "name": "ssn",
        "strategy": "fpe",
        "namespace": "ssn_ns",
        "provider_config": {"charset": "digits"},
    },
    {"name": "email", "strategy": "hash", "namespace": "email_ns"},
]


THREE_COLUMNS = [
    {
        "name": "ssn",
        "strategy": "fpe",
        "namespace": "ssn_ns",
        "provider_config": {"charset": "digits"},
    },
    {"name": "email", "strategy": "hash", "namespace": "email_ns"},
    {"name": "visits", "strategy": "hash", "namespace": "visits_ns"},
]


# One explicit Arrow schema for the source file, so an empty frame keeps the types a populated
# one has (pandas writes an empty object column as float64 or null).
SOURCE_SCHEMA = pa.schema([("ssn", pa.string()), ("email", pa.string()), ("visits", pa.int64())])


def frame(rows: int = 200) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ssn": [f"{i:09d}" for i in range(rows)],
            "email": [f"user{i}@example.com" for i in range(rows)],
            "visits": list(range(rows)),  # int64: typed parquet column
        }
    )


def three_column_pipeline(tmp_path: Path, *, src_fmt: str, tgt_fmt: str, rows: int = 200) -> Path:
    src = tmp_path / f"in.{src_fmt}"
    df = frame(rows)
    if src_fmt == "parquet":
        pq.write_table(pa.Table.from_pandas(df, schema=SOURCE_SCHEMA, preserve_index=False), src)
    else:
        df.to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": file_source(src, src_fmt)},
        "tables": [{"name": "accounts", "columns": THREE_COLUMNS}],
        "targets": {
            "accounts": {
                "type": "file",
                "format": tgt_fmt,
                "path": str(tmp_path / f"out.{tgt_fmt}"),
            }
        },
    }
    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return p


NESTED_SCHEMA = pa.schema(
    [
        ("email", pa.string()),
        ("addr", pa.struct([("city", pa.string()), ("zip", pa.int32())])),
        ("tags", pa.list_(pa.string())),
        ("attrs", pa.map_(pa.string(), pa.string())),
    ]
)


NESTED_ROWS = {
    "email": ["a0@example.com", "a1@example.com", "a2@example.com"],
    "addr": [{"city": "c0", "zip": 0}, {"city": "c1", "zip": 1}, None],
    "tags": [["t0", "x"], ["t1", "x"], None],
    "attrs": [[("k", "v0")], [("k", "v1")], None],
}


def nested_table(*, with_email: bool) -> pa.Table:
    """Fixture F (with `email`) or F-N (every column nested). The last row is null in
    every nested column, so chunk size 2 ends on a null-only single-row chunk."""
    fields = [f for f in NESTED_SCHEMA if with_email or f.name != "email"]
    schema = pa.schema(fields)
    return pa.table({f.name: NESTED_ROWS[f.name] for f in fields}, schema=schema)


def nested_pipeline(tmp_path: Path, table: pa.Table, *, tgt_fmt: str = "parquet") -> Path:
    src = tmp_path / "nested_in.parquet"
    pq.write_table(table, src)
    columns = [
        {"name": n, "strategy": "redact" if n == "email" else "passthrough"}
        for n in table.schema.names
    ]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": file_source(src, "parquet")},
        "tables": [{"name": "people", "columns": columns}],
        "targets": {
            "people": {
                "type": "file",
                "format": tgt_fmt,
                "path": str(tmp_path / f"nested_out.{tgt_fmt}"),
            }
        },
    }
    p = tmp_path / "nested_pipeline.yaml"
    p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return p


BIG = 2**53 + 1


def field(name: str, typ: pa.DataType, *, nullable: bool = True, fid: int | None = None):
    meta = {"PARQUET:field_id": str(fid)} if fid is not None else None
    return pa.field(name, typ, nullable=nullable, metadata=meta)


def fixture_f() -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(9), pa.int64()),
            "n": pa.array([10, 20, 30, BIG, None, 60, None, None, None], pa.int64()),
            "u": pa.array([1, 2**63 + 5, 2**64 - 1, 7, None, 9, None, None, None], pa.uint64()),
            "d": pa.array([date(2020, 1, 1 + i) for i in range(4)] + [None] * 5, pa.date32()),
            "email": pa.array([f"u{i}@example.com" for i in range(6)] + [None] * 3, pa.string()),
        }
    )


def fixture_m() -> pa.Table:
    nul = [None, None, None]
    fields = [
        field("i8", pa.int8(), fid=1),
        field("u16", pa.uint16(), fid=2),
        field("u64", pa.uint64(), fid=3),
        field("d128", pa.decimal128(12, 2), fid=4),
        field("d256", pa.decimal256(40, 2), fid=5),
        field("dic", pa.dictionary(pa.int32(), pa.string()), fid=6),
        field("ts", pa.timestamp("us", tz="UTC"), fid=7),
        field("req", pa.int64(), nullable=False, fid=8),
        field("f", pa.float64(), fid=9),
        field("email", pa.string(), fid=10),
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


def typed_config(
    tmp_path: Path,
    table: pa.Table,
    *,
    hashed: tuple[str, ...] = ("email",),
    tgt_fmt: str = "parquet",
    when: dict[str, str] | None = None,
    name: str = "t",
) -> Path:
    src = tmp_path / f"{name}_src.parquet"
    pq.write_table(table, src)
    columns = []
    for col in table.column_names:
        spec: dict = (
            {"name": col, "strategy": "hash", "namespace": f"{col}_ns"}
            if col in hashed
            else {"name": col, "strategy": "passthrough"}
        )
        if when and col in when:
            spec["when"] = when[col]
        columns.append(spec)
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


REFUSED_SOURCES = {
    "time64_ns": pa.table(
        {
            "t": pa.array([1, 2, 3, 3_600_000_000_000 + 987654321], pa.time64("ns")),
            "email": ["a@x.com", "b@x.com", "c@x.com", "d@x.com"],
        }
    ),
}


# A bad value past the 10,000-row preflight sample reaches the engine, so the cells that use
# these run the whole `decoy run` path.
LATE_ROWS = 80_001


LATE = {
    "time64_ns": (
        pa.time64("ns"),
        lambda i: i * 1000 if i < LATE_ROWS - 1 else 3_600_987_654_321,
        ("3600987654321", "987654321", "nanoseconds"),
    ),
}


def late_source(case: str) -> pa.Table:
    typ, value, _ = LATE[case]
    return pa.table(
        {
            "t": pa.array([value(i) for i in range(LATE_ROWS)], typ),
            "email": [f"u{i}@x.com" for i in range(LATE_ROWS)],
        }
    )


# Engine 0.28.9 (#929) refuses source dates outside years 1 to 9999. The calendar bounds are day
# numbers 2_932_896 (9999-12-31) and -719_162 (0001-01-01).
DATE_LAST_DAY = 2_932_896


DATE_FIRST_DAY = -719_162


FAR_DAY = -1_000_000


def far_date_source() -> pa.Table:
    return pa.table(
        {
            "t": pa.array(
                [i % 1000 if i < LATE_ROWS - 1 else FAR_DAY for i in range(LATE_ROWS)],
                pa.date32(),
            ),
            "email": [f"u{i}@x.com" for i in range(LATE_ROWS)],
        }
    )


# --- inputs the tests used to spell inline -----------------------------------------------

FAKER_POOL_COLUMNS = [
    {
        "name": "email",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "email_ns",
        "provider_config": {"pool_size": 25},
    },
    {"name": "ssn", "strategy": "hash", "namespace": "ssn_ns"},
]

FAKER_NO_POOL_COLUMNS = [
    {
        "name": "email",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "email_ns",
    }
]


def frame_with_null_email(rows: int = 20) -> pd.DataFrame:
    df = frame(rows)
    df.loc[3, "email"] = None
    return df


def empty_required_table() -> pa.Table:
    schema = pa.schema([field("req", pa.int64(), nullable=False), field("email", pa.string())])
    return schema.empty_table()


def header_only_csv_config(tmp_path: Path) -> Path:
    """A CSV source with a header and no row, hashed to a CSV target `o.csv`."""
    src = tmp_path / "e.csv"
    src.write_text("email\n", encoding="utf-8")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": file_source(src, "csv")},
        "tables": [
            {"name": "t", "columns": [{"name": "email", "strategy": "hash", "namespace": "e"}]}
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    path = tmp_path / "e.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def all_null_masked_table() -> pa.Table:
    nul = [None, None]
    return pa.table(
        {
            "h": pa.array(["a", "b", *nul], pa.string()),
            "t": pa.array(["abcdef", "ghijkl", *nul], pa.string()),
            "r": pa.array(["x", "y", *nul], pa.string()),
            "c": pa.array(["p", "q", *nul], pa.string()),
        }
    )


ALL_NULL_MASKED_SPECS = {
    "h": {"strategy": "hash", "namespace": "h_ns"},
    "t": {"strategy": "truncate", "provider_config": {"length": 3}},
    "r": {"strategy": "redact"},
    "c": {
        "strategy": "categorical",
        "deterministic": True,
        "namespace": "c_ns",
        "provider_config": {"categories": ["p", "q", "z"]},
    },
}


def all_null_masked_config(tmp_path: Path) -> Path:
    """A typed config for `all_null_masked_table` with its column declarations replaced by
    `ALL_NULL_MASKED_SPECS` (the typed builder only knows hash and passthrough)."""
    cfg = typed_config(tmp_path, all_null_masked_table(), hashed=())
    data = yaml.safe_load(cfg.read_text())
    data["tables"][0]["columns"] = [{"name": k, **v} for k, v in ALL_NULL_MASKED_SPECS.items()]
    cfg.write_text(yaml.safe_dump(data), encoding="utf-8")
    return cfg


def calendar_extremes_source() -> pa.Table:
    return pa.table(
        {
            "t": pa.array([0, DATE_FIRST_DAY, DATE_LAST_DAY, 1], pa.date32()),
            "email": ["a@x.com", "b@x.com", "c@x.com", "d@x.com"],
        }
    )


def write_corrupt_row_group(path: Path, table: pa.Table) -> None:
    """Write `table` as three Snappy row groups and damage the second one's `email` pages, so a
    read fails after rows flowed. `table` needs 150,000 rows and an `email` column in position 1."""
    pq.write_table(table, path, compression="snappy", row_group_size=50_000)
    meta = pq.ParquetFile(path).metadata
    assert meta.num_row_groups == 3
    raw = bytearray(path.read_bytes())
    col = meta.row_group(1).column(1)
    start = col.dictionary_page_offset or col.data_page_offset
    end = start + col.total_compressed_size
    raw[start + 20 : end - 20] = b"\xff" * (end - start - 40)
    path.write_bytes(bytes(raw))
