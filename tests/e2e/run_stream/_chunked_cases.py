"""The configs the S2-0 digest pin runs under `decoy run --chunked` (plan 17.5, 17.14, 17.15).

A case builds its sources and config under a root that exists and returns the config path. The
configs of `tests/e2e/test_run_chunked*.py` come from `tests/chunked_fixtures.py`, the module those
tests build from, so their inputs here are theirs. The shapes below that are new to the pin are
the extra ones of 17.14 (C1, C2, C3, C5, C6, C8) and 17.15.
"""

from __future__ import annotations

import gzip
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from tests.chunked_fixtures import (
    FAKER_NO_POOL_COLUMNS,
    FAKER_POOL_COLUMNS,
    REFUSED_SOURCES,
    SAFE_COLUMNS,
    SOURCE_SCHEMA,
    THREE_COLUMNS,
    all_null_masked_config,
    calendar_extremes_source,
    csv_pipeline,
    empty_required_table,
    field,
    fixture_f,
    fixture_m,
    frame,
    frame_with_null_email,
    header_only_csv_config,
    late_source,
    nested_pipeline,
    nested_table,
    three_column_pipeline,
    typed_config,
    write_corrupt_row_group,
)
from tests.csv_sources import file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

DEFAULT_SIZES = (2, 3)
LATE_SIZE = 20_000
CORRUPT_ROW_GROUP_SIZE = 50_000

FPE_SSN, HASH_EMAIL, HASH_VISITS = THREE_COLUMNS


@dataclass(frozen=True)
class Case:
    name: str
    build: Callable[[Path], Path]
    sizes: tuple[int, ...] = DEFAULT_SIZES
    # Set for a case whose source table the C8 test must find no cell of in the output. The
    # builder is handed the same table, so the writer and the assertion share one registration.
    source: Callable[[], pa.Table] | None = None


CASES: dict[str, Case] = {}


def case(
    name: str,
    sizes: tuple[int, ...] = DEFAULT_SIZES,
    source: Callable[[], pa.Table] | None = None,
) -> Callable[[Callable], Callable]:
    def register(build: Callable) -> Callable:
        if source is None:
            CASES[name] = Case(name, build, sizes)
        else:
            CASES[name] = Case(name, lambda root: build(root, source()), sizes, source)
        return build

    return register


# --- configs of tests/e2e/test_run_chunked.py ------------------------------------------


@case("csv_fpe_hash")
def _csv_fpe_hash(root: Path) -> Path:
    return csv_pipeline(root, SAFE_COLUMNS)


@case("csv_faker_deterministic_pool")
def _csv_faker_pool(root: Path) -> Path:
    return csv_pipeline(root, FAKER_POOL_COLUMNS)


@case("csv_faker_deterministic_no_pool")
def _csv_faker_no_pool(root: Path) -> Path:
    return csv_pipeline(root, FAKER_NO_POOL_COLUMNS)


# --- configs of tests/e2e/test_run_chunked_parquet.py -----------------------------------


@case("pq_to_pq")
def _pq_to_pq(root: Path) -> Path:
    return three_column_pipeline(root, src_fmt="parquet", tgt_fmt="parquet")


@case("csv_to_pq")
def _csv_to_pq(root: Path) -> Path:
    return three_column_pipeline(root, src_fmt="csv", tgt_fmt="parquet")


@case("pq_to_csv")
def _pq_to_csv(root: Path) -> Path:
    return three_column_pipeline(root, src_fmt="parquet", tgt_fmt="csv")


@case("pq_empty_to_pq")
def _pq_empty(root: Path) -> Path:
    return three_column_pipeline(root, src_fmt="parquet", tgt_fmt="parquet", rows=0)


@case("pq_nulls")
def _pq_nulls(root: Path) -> Path:
    cfg = three_column_pipeline(root, src_fmt="parquet", tgt_fmt="parquet")
    frame_with_null_email().to_parquet(root / "in.parquet", index=False)
    return cfg


@case("csv_header_only")
def _csv_header_only(root: Path) -> Path:
    return header_only_csv_config(root)


@case("nested_with_email")
def _nested_f(root: Path) -> Path:
    return nested_pipeline(root, nested_table(with_email=True))


@case("nested_only")
def _nested_fn(root: Path) -> Path:
    return nested_pipeline(root, nested_table(with_email=False))


@case("typed_f_pq")
def _typed_f_pq(root: Path) -> Path:
    return typed_config(root, fixture_f())


@case("typed_f_csv")
def _typed_f_csv(root: Path) -> Path:
    return typed_config(root, fixture_f(), tgt_fmt="csv")


@case("typed_f_reversed_pq")
def _typed_f_reversed(root: Path) -> Path:
    """AT-C4: the first chunk is all null in the typed columns."""
    return typed_config(root, fixture_f().take(list(range(8, -1, -1))))


@case("typed_m_pq")
def _typed_m_pq(root: Path) -> Path:
    return typed_config(root, fixture_m())


@case("typed_m_csv")
def _typed_m_csv(root: Path) -> Path:
    return typed_config(root, fixture_m(), tgt_fmt="csv")


@case("all_null_masked_chunks")
def _all_null_masked(root: Path) -> Path:
    return all_null_masked_config(root)


@case("empty_required_column_pq")
def _empty_required(root: Path) -> Path:
    return typed_config(root, empty_required_table())


@case("time64_ns_passthrough")
def _time64(root: Path) -> Path:
    return typed_config(root, REFUSED_SOURCES["time64_ns"])


@case("date_calendar_extremes")
def _date_extremes(root: Path) -> Path:
    return typed_config(root, calendar_extremes_source())


@case("time64_ns_late_value", sizes=(LATE_SIZE,))
def _time64_late(root: Path) -> Path:
    return typed_config(root, late_source("time64_ns"))


# --- shapes new to the pin (17.5, 17.14, 17.15) -----------------------------------------


def _write_config(
    root: Path,
    sources: dict[str, str],
    tables: list[dict[str, Any]],
    targets: dict[str, str],
    relationships: list[dict[str, Any]] | None = None,
) -> Path:
    """`sources` and `targets` map a table to a file name under `src/` and `out/`."""

    def fmt(file_name: str) -> str:
        return "parquet" if file_name.removesuffix(".gz").endswith(".parquet") else "csv"

    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {t: file_source(root / "src" / f, fmt(f)) for t, f in sources.items()},
        "tables": tables,
        "targets": {
            t: {"type": "file", "format": fmt(f), "path": str(root / "out" / f)}
            for t, f in targets.items()
        },
    }
    if relationships:
        cfg["relationships"] = relationships
    path = root / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _dirs(root: Path) -> Path:
    (root / "src").mkdir()
    (root / "out").mkdir()
    return root / "src"


def _put_frame(path: Path, df: pd.DataFrame) -> None:
    if path.suffix == ".parquet":
        pq.write_table(pa.Table.from_pandas(df, schema=SOURCE_SCHEMA, preserve_index=False), path)
    else:
        df.to_csv(path, index=False)


def _one_table(root: Path, src: str, tgt: str, columns: list[dict[str, Any]]) -> Path:
    return _write_config(root, {"t": src}, [{"name": "t", "columns": columns}], {"t": tgt})


@case("csv_gz_source")
def _csv_gz(root: Path) -> Path:
    body = frame(20)[["ssn", "email"]].to_csv(index=False).encode()
    (_dirs(root) / "in.csv.gz").write_bytes(gzip.compress(body, mtime=0))
    return _one_table(root, "in.csv.gz", "t.csv", [FPE_SSN, HASH_EMAIL])


@case("zero_byte_csv")
def _zero_byte_csv(root: Path) -> Path:
    (_dirs(root) / "in.csv").write_bytes(b"")
    return _one_table(root, "in.csv", "t.csv", [HASH_EMAIL])


@case("two_tables")
def _two_tables(root: Path) -> Path:
    src = _dirs(root)
    frame(11)[["ssn", "email"]].to_csv(src / "a.csv", index=False)
    _put_frame(src / "b.parquet", frame(7))
    tables = [
        {"name": "a", "columns": [FPE_SSN, HASH_EMAIL]},
        {"name": "b", "columns": THREE_COLUMNS},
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
    schema = pa.schema([field("email", pa.string())])
    pq.write_table(
        pa.Table.from_pandas(df, schema=schema, preserve_index=False), _dirs(root) / "in.parquet"
    )
    return _one_table(root, "in.parquet", "t.parquet", [HASH_EMAIL])


@case("empty_pq_to_csv_existing_target")
def _empty_to_existing_csv(root: Path) -> Path:
    """C1: base writes nothing for an empty Parquet source, so the old file stays as it is."""
    src = _dirs(root)
    _put_frame(src / "in.parquet", frame(0))
    cfg = _one_table(root, "in.parquet", "t.csv", THREE_COLUMNS)
    (root / "out" / "t.csv").write_bytes(b"keep,me\n1,2\n")
    return cfg


@case("fpe_join_group")
def _fpe_join_group(root: Path) -> Path:
    """C5: base calls `run_mask_chunked` and runs a join group the auto route would veto."""
    df = frame(12)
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
    frame(10)[["ssn", "email"]].to_csv(src / "good.csv", index=False)
    pq.write_table(late_source("time64_ns"), src / "audit.parquet")
    audit = [
        {"name": "t", "strategy": "passthrough"},
        {"name": "email", "strategy": "hash", "namespace": "audit_ns", "when": "email != 'q'"},
    ]
    tables = [
        {"name": "good", "columns": [FPE_SSN, HASH_EMAIL]},
        {"name": "audit", "columns": audit},
    ]
    return _write_config(
        root, {"good": "good.csv", "audit": "audit.parquet"}, tables, {"good": "good.csv"}
    )


# --- C8: a Parquet decoder error ends the run with a coded refusal ----------------------


# Every cell of both tables is a value no run's output holds by chance. The output carries hex
# digests, and a 7-digit id turned up inside one (1 run in 3), so numbers have 10 digits and
# strings carry a unique prefix or digit run of 9 characters or more.


def corrupt_footer_table() -> pa.Table:
    n = 9
    return pa.table(
        {
            "ssn": [f"7{i:08d}" for i in range(n)],
            "email": [f"user{i}@example.com" for i in range(n)],
            "visits": [7_000_000_000 + i for i in range(n)],
        },
        schema=SOURCE_SCHEMA,
    )


def corrupt_row_group_table() -> pa.Table:
    n = 150_000
    return pa.table(
        {"id": [7_000_000_000 + i for i in range(n)], "email": [f"user{i}@x.com" for i in range(n)]}
    )


@case("corrupt_footer_pq", source=corrupt_footer_table)
def _corrupt_footer(root: Path, table: pa.Table) -> Path:
    """The last row group is intact; the footer's metadata bytes are damaged."""
    src = _dirs(root)
    pq.write_table(table, src / "in.parquet")
    raw = bytearray((src / "in.parquet").read_bytes())
    raw[-30:-8] = b"\xff" * 22
    (src / "in.parquet").write_bytes(bytes(raw))
    return _one_table(root, "in.parquet", "t.parquet", THREE_COLUMNS)


@case("corrupt_row_group_pq", sizes=(CORRUPT_ROW_GROUP_SIZE,), source=corrupt_row_group_table)
def _corrupt_row_group(root: Path, table: pa.Table) -> Path:
    """The second of three Snappy row groups is damaged, so the read fails after rows flowed."""
    write_corrupt_row_group(_dirs(root) / "in.parquet", table)
    columns = [{"name": "id", "strategy": "passthrough"}, HASH_EMAIL]
    return _one_table(root, "in.parquet", "t.parquet", columns)
