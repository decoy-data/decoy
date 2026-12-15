"""Seeded, chunked Parquet fixtures for the PERF-GUIDE benchmark (not shipped in the wheel).

The same seed, row count and pins give the same bytes on every host. Rows are built one row group
at a time, so memory stays at one row group however large the fixture is, and a fixture that
exists is never rewritten. Standard library, numpy and pyarrow only; no private product module.

Design points:
- Every non-null value of a column a Faker or redact strategy treats carries a `pgmark` marker
  and the row id, so no provider can reproduce a source value by chance. `email` is always the
  whole-field address `pgmark<id>@scan.invalid`, so the regex pre-scan detector flags it.
- `birth_date` and `order_date` are drawn from `DATE_SPAN_DAYS` (at least 20,000) distinct days.
  `date_shift` keys its offset by the source value, so equal dates share one offset. Many distinct
  dates keep the changed share of a shifted column near 60/61.
- The disk check runs first and groups every needed path by device. A write goes to
  `.staging-<random>/` under the fixture root, is verified against its own pins, then is renamed
  to the final name in one step. A killed writer leaves only a staging folder. Writers on one
  root take an exclusive lock, and the holder removes stale staging folders before it checks disk.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import secrets
import shutil
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

SEED = 20261124
ROW_GROUP_ROWS = 1_000_000
COMPRESSION = "snappy"
PINS_SCHEMA = 1
MARKER = "pgmark"
EMAIL_DOMAIN = "scan.invalid"
NULL_RATE = 0.05  # `phone` and `street`
DATE_BASE_DAY = -7305  # 1950-01-01 as days since 1970-01-01
DATE_SPAN_DAYS = 30_000  # distinct days a date column can hold; the plan needs at least 20,000
STATUSES = ("active", "closed", "pending", "suspended", "trial")
CHANNELS = ("web", "store", "phone", "partner")
# Columns whose non-null values carry a marker (`email` is built separately, always whole-field).
MARKED = {
    "customers": ("first_name", "last_name", "phone", "ssn", "street", "city", "postcode"),
    "orders": ("note",),
}
_TABLE_CODE = {"customers": 1, "orders": 2}
_BYTES_PER_ROW = {"customers": 160, "orders": 80}  # a safe over-estimate for the disk check
_ESTIMATE_SLACK = 1.5

SCHEMAS = {
    "customers": pa.schema(
        [
            ("customer_id", pa.int64()),
            ("first_name", pa.string()),
            ("last_name", pa.string()),
            ("email", pa.string()),
            ("phone", pa.string()),
            ("ssn", pa.string()),
            ("street", pa.string()),
            ("city", pa.string()),
            ("postcode", pa.string()),
            ("birth_date", pa.date32()),
            ("balance", pa.float64()),
            ("status", pa.string()),
        ]
    ),
    "orders": pa.schema(
        [
            ("order_id", pa.int64()),
            ("customer_id", pa.int64()),
            ("order_date", pa.date32()),
            ("amount", pa.float64()),
            ("channel", pa.string()),
            ("note", pa.string()),
        ]
    ),
}


class FixtureError(RuntimeError):
    """The fixture cannot be written or does not match its pins. Messages carry no data values."""


class DiskShort(FixtureError):
    """A device has less free space than the run needs."""


@dataclass(frozen=True)
class DiskNeed:
    """Bytes a run will put under `path`. Needs on one device are summed before the check."""

    path: Path
    bytes: int


# The one table-to-file mapping: the writer, the verifier, the input record and the campaign
# manifest all take a table's physical file name from here.
PARQUET_FILES = {table: f"{table}.parquet" for table in SCHEMAS}


def table_file(table: str) -> str:
    return PARQUET_FILES[table]


def estimate_fixture_bytes(tables: Iterable[str], rows: int) -> int:
    """A conservative size for the fixture files, used when the caller gives no budget."""
    total = sum(_BYTES_PER_ROW[t] * rows for t in tables)
    return int(total * _ESTIMATE_SLACK)


def _existing_ancestor(path: Path) -> Path:
    probe = path.absolute()
    while not probe.exists():
        probe = probe.parent
    return probe


def check_disk(needs: Sequence[DiskNeed]) -> None:
    """Refuse before any file is written when a device is short. Names the device and shortfall."""
    wanted: dict[int, int] = {}
    free: dict[int, int] = {}
    for need in needs:
        probe = _existing_ancestor(need.path)
        device = os.stat(probe).st_dev
        wanted[device] = wanted.get(device, 0) + need.bytes
        if device not in free:
            stat = os.statvfs(probe)
            free[device] = stat.f_bavail * stat.f_frsize
    for device, need_bytes in wanted.items():
        if free[device] < need_bytes:
            raise DiskShort(
                f"device {device} has {free[device]} bytes free and the run needs {need_bytes}: "
                f"short by {need_bytes - free[device]} bytes"
            )


def fixture_pins(row_group_rows: int = ROW_GROUP_ROWS, seed: int = SEED) -> dict[str, object]:
    """Every setting that changes the bytes. Recorded in `fixture.json` and compared on a check."""
    return {
        "schema": PINS_SCHEMA,
        "seed": seed,
        "generator": f"numpy {np.__version__} PCG64 SeedSequence([seed, table, chunk])",
        "pyarrow": pa.__version__,
        "compression": COMPRESSION,
        "row_group_rows": row_group_rows,
        "dictionary": True,
        "statistics": True,
        "data_page_version": "1.0",
        "parquet_version": "2.6",
        "marker": MARKER,
        "date_base_day": DATE_BASE_DAY,
        "date_span_days": DATE_SPAN_DAYS,
        "null_rate": NULL_RATE,
    }


def fixture_name(tables: Sequence[str], rows: int, seed: int = SEED) -> str:
    return f"{'+'.join(tables)}-{rows}-s{seed}"


# --- row generation -------------------------------------------------------------------------


def _generator(seed: int, table: str, chunk: int) -> np.random.Generator:
    sequence = np.random.SeedSequence([seed, _TABLE_CODE[table], chunk])
    return np.random.Generator(np.random.PCG64(sequence))


def _permute(index: np.ndarray, rows: int) -> np.ndarray:
    """A fixed permutation of 0..rows-1: an affine map with a step coprime to `rows`."""
    step = int(rows * 0.6180339887) | 1
    while math.gcd(step, rows) != 1:
        step += 2
    return (index * step + 1) % rows


def _text(ids: np.ndarray, suffix: str) -> pa.Array:
    parts = pa.array(ids, pa.int64()).cast(pa.string())
    return pc.binary_join_element_wise(MARKER, parts, suffix, "")


def _with_nulls(values: pa.Array, mask: np.ndarray) -> pa.Array:
    return pc.if_else(pa.array(mask), pa.scalar(None, values.type), values)


def _choice(rng: np.random.Generator, values: Sequence[str], count: int) -> pa.Array:
    return pa.array(np.asarray(values, dtype=object)[rng.integers(0, len(values), count)])


def _dates(rng: np.random.Generator, count: int) -> pa.Array:
    days = rng.integers(DATE_BASE_DAY, DATE_BASE_DAY + DATE_SPAN_DAYS, count).astype(np.int32)
    return pa.array(days, pa.date32())


def _build_chunk(table: str, first: int, count: int, rows: int, seed: int, chunk: int) -> pa.Table:
    """Rows `first .. first+count` of `table`. The only place a row group is held in memory."""
    rng = _generator(seed, table, chunk)
    ids = np.arange(first, first + count, dtype=np.int64)
    if table == "customers":
        columns = {
            "customer_id": pa.array(_permute(ids, rows)),
            "first_name": _text(ids, "_fn"),
            "last_name": _text(ids, "_ln"),
            "email": _text(ids, f"@{EMAIL_DOMAIN}"),
            "phone": _with_nulls(_text(ids, "_ph"), rng.random(count) < NULL_RATE),
            "ssn": _text(ids, "_ss"),
            "street": _with_nulls(_text(ids, "_st"), rng.random(count) < NULL_RATE),
            "city": _text(ids, "_ci"),
            "postcode": _text(ids, "_pc"),
            "birth_date": _dates(rng, count),
            "balance": pa.array(rng.exponential(2500.0, count)),
            "status": _choice(rng, STATUSES, count),
        }
    else:
        # Squaring a uniform draw skews orders to low customer indexes: some customers have many
        # orders and some none. Every index is below `rows`, so every id exists in `customers`.
        skewed = np.minimum((rng.random(count) ** 2 * rows).astype(np.int64), rows - 1)
        columns = {
            "order_id": pa.array(ids),
            "customer_id": pa.array(_permute(skewed, rows)),
            "order_date": _dates(rng, count),
            "amount": pa.array(rng.exponential(120.0, count)),
            "channel": _choice(rng, CHANNELS, count),
            "note": _text(ids, "_nt"),
        }
    return pa.table(columns, schema=SCHEMAS[table])


# --- writing --------------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_table_file(path: Path, table: str, rows: int, seed: int, row_group_rows: int) -> None:
    writer = pq.ParquetWriter(
        path,
        SCHEMAS[table],
        compression=COMPRESSION,
        use_dictionary=True,
        write_statistics=True,
        data_page_version="1.0",
        version="2.6",
    )
    try:
        for chunk, first in enumerate(range(0, rows, row_group_rows)):
            count = min(row_group_rows, rows - first)
            writer.write_table(_build_chunk(table, first, count, rows, seed, chunk))
    finally:
        writer.close()


def verify_fixture(
    directory: Path,
    pins: dict[str, object],
    *,
    tables: Sequence[str],
    rows: int,
    expected_sha256: dict[str, str] | None = None,
) -> None:
    """Check a fixture folder is the one asked for: record, pins, tables, rows and every sha256.

    The record is not trusted to say which files exist: the table set, the row count and the file
    names are compared with the request, and each file is hashed. `expected_sha256` (the caller's
    own pins) is compared with the recorded digests as well.
    """
    try:
        record = json.loads((directory / "fixture.json").read_text())
    except (OSError, ValueError) as error:
        raise FixtureError(f"unreadable fixture record in {directory.name}") from error
    if not isinstance(record, dict) or record.get("schema") != PINS_SCHEMA:
        raise FixtureError(f"fixture record schema differs in {directory.name}")
    if record.get("pins") != pins:
        raise FixtureError(f"fixture pins differ from the current pins in {directory.name}")
    files = record.get("files")
    if (
        record.get("rows") != rows
        or record.get("tables") != list(tables)
        or not isinstance(files, dict)
        or set(files) != set(tables)
    ):
        raise FixtureError(f"fixture record does not match the request in {directory.name}")
    for table in tables:
        entry = files[table]
        path = directory / table_file(table)
        if not isinstance(entry, dict) or entry.get("file") != path.name or not path.is_file():
            raise FixtureError(f"file of {table} is missing in {directory.name}")
        digest = _sha256(path)
        if digest != entry.get("sha256"):
            raise FixtureError(f"sha256 of {table} differs from its pin in {directory.name}")
        if expected_sha256 is not None and digest != expected_sha256.get(path.name):
            raise FixtureError(f"sha256 of {table} differs from its pin")


def describe_inputs(directory: Path, tables: Sequence[str]) -> list[dict[str, object]]:
    """One entry per fixture file: table, physical file name, rows, on-disk bytes, sha256.

    Call it after `verify_fixture`: the digest comes from the record that check just compared with
    the file, the rows and bytes from the file itself.
    """
    files = json.loads((directory / "fixture.json").read_text())["files"]
    found = []
    for table in tables:
        path = directory / files[table]["file"]
        found.append(
            {
                "table": table,
                "file": path.name,
                "rows": pq.ParquetFile(path).metadata.num_rows,
                "bytes": path.stat().st_size,
                "sha256": files[table]["sha256"],
            }
        )
    return found


@contextmanager
def _root_lock(root: Path) -> Iterator[None]:
    """One writer per fixture root: stale staging is reclaimed only while holding this lock."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".writer.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def write_fixture(
    root: Path,
    tables: Sequence[str],
    rows: int,
    *,
    seed: int = SEED,
    row_group_rows: int = ROW_GROUP_ROWS,
    needs: Sequence[DiskNeed] = (),
    fixture_bytes: int | None = None,
    expected_sha256: dict[str, str] | None = None,
    before_rename: Callable[[Path], None] | None = None,
) -> Path:
    """Write (or find) the fixture for `tables` at `rows` and return its folder.

    `needs` lists every other path the run will use, with its bytes; it is checked on every call.
    The fixture's own budget is `fixture_bytes` (default: a conservative estimate) under `root`,
    charged only for a fresh write. An existing fixture is verified (including `expected_sha256`)
    and returned untouched. `expected_sha256` maps a physical file name (`customers.parquet`) to
    the pinned digest a fresh write must match before it is renamed into place. `before_rename` is a test seam.
    """
    for table in tables:
        if table not in SCHEMAS:
            raise FixtureError(f"unknown table: {table}")
    if rows < 1 or row_group_rows < 1:
        raise FixtureError("rows and row_group_rows must be positive")
    final = root / fixture_name(tables, rows, seed)
    pins = fixture_pins(row_group_rows, seed)
    own = estimate_fixture_bytes(tables, rows) if fixture_bytes is None else fixture_bytes

    def reuse() -> Path:
        verify_fixture(final, pins, tables=tables, rows=rows, expected_sha256=expected_sha256)
        check_disk(list(needs))
        return final

    if not root.exists():
        check_disk([DiskNeed(root, own), *needs])  # refuse before the root is even created
    with _root_lock(root):
        # Reclaim first, so a killed writer's leftovers never count against a reuse or a retry.
        for stale in root.glob(".staging-*"):
            shutil.rmtree(stale, ignore_errors=True)
        if final.exists():
            return reuse()
        check_disk([DiskNeed(root, own), *needs])
        staging = root / f".staging-{secrets.token_hex(6)}"
        staging.mkdir(mode=0o700)
        files: dict[str, dict[str, object]] = {}
        for table in tables:
            path = staging / table_file(table)
            _write_table_file(path, table, rows, seed, row_group_rows)
            digest = _sha256(path)
            if expected_sha256 is not None and digest != expected_sha256.get(path.name):
                raise FixtureError(f"sha256 of {table} differs from its pin")
            files[table] = {"file": path.name, "sha256": digest, "bytes": path.stat().st_size}
        record = {
            "schema": PINS_SCHEMA,
            "rows": rows,
            "tables": list(tables),
            "pins": pins,
            "files": files,
        }
        (staging / "fixture.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        verify_fixture(staging, pins, tables=tables, rows=rows)
        if before_rename is not None:
            before_rename(staging)
        os.rename(staging, final)  # one step; fails if `final` appeared meanwhile
    return final
