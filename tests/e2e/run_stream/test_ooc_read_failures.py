"""A failed key read on the out-of-core route: the text, the exit code and no data text.

Engine 0.28.22 passes a full disk and a memory failure through as themselves. The failure is
injected at `register_stream`, where the engine hands DuckDB a key stream.
"""

from __future__ import annotations

import contextlib
import errno
import json
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from decoy_engine.fileaccess.adapters import duckdb as duckdb_adapter
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import full_disk_reason
from decoy.cli.run._value_free import is_out_of_memory
from tests.csv_sources import file_source
from tests.e2e.run_stream._support import write_config
from tests.e2e.run_stream.test_lazy_fk_shapes import _shape
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

CANARY = "CANARY-OOC-4417"
_DISK_FULL = "run failed (No space left on device)."
_NO_MEMORY = "the run ran out of memory."


def _config(tmp: Path) -> Path:
    data, tables, rels = _shape("parent_child", text_keys=True)
    for name, cols in data.items():
        pq.write_table(pa.table(cols), tmp / f"{name}.parquet")
    return write_config(
        tmp / "p.yaml",
        {
            "version": 2,
            "global_settings": {"seed": 2, "mask_secret_ref": TEST_MASK_SECRET_REF},
            "sources": {n: file_source(tmp / f"{n}.parquet", "parquet") for n in data},
            "tables": tables,
            "relationships": rels,
            "targets": {
                n: {"type": "file", "format": "csv", "path": str(tmp / "o" / f"{n}.csv")}
                for n in data
            },
        },
    )


def _fail_key_reads(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> list[str]:
    """Every key stream raises `failure` on its first batch. Returns the streams that were read."""
    read: list[str] = []
    real = duckdb_adapter.register_stream

    @contextlib.contextmanager
    def failing(conn: object, name: str, reader: pa.RecordBatchReader) -> Iterator[None]:
        def batches() -> Iterator[pa.RecordBatch]:
            read.append(name)
            raise failure
            yield

        with real(conn, name, pa.RecordBatchReader.from_batches(reader.schema, batches())):
            yield

    monkeypatch.setattr(duckdb_adapter, "register_stream", failing)
    return read


@pytest.mark.parametrize(
    ("failure", "exit_code", "text"),
    [
        (OSError(errno.ENOSPC, CANARY), 3, _DISK_FULL),
        (OSError(errno.ENOMEM, CANARY), 5, _NO_MEMORY),
        (MemoryError(CANARY), 5, _NO_MEMORY),
        (pa.ArrowMemoryError(CANARY), 5, _NO_MEMORY),
        (duckdb.OutOfMemoryException(CANARY), 5, _NO_MEMORY),
        (RuntimeError(CANARY), 3, "run failed (Exception)."),
    ],
    ids=["disk-full", "enomem", "memory", "arrow-memory", "duckdb-memory", "other"],
)
def test_key_read_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
    exit_code: int,
    text: str,
) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)
    config = _config(tmp_path)
    read = _fail_key_reads(monkeypatch, failure)

    result = CliRunner().invoke(app, ["run", str(config), "--json", "--verbose"])

    assert read, "the run did not take the route that streams its keys"
    assert result.exit_code == exit_code, result.output
    error = json.loads(result.stdout.strip().splitlines()[0])["error"]
    assert error == text
    assert CANARY not in result.stdout + result.stderr
    assert not list(tmp_path.rglob("o/*.csv"))


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT, errno.EIO])
def test_only_a_full_disk_or_quota_is_named(number: int) -> None:
    reason = full_disk_reason(OSError(number, CANARY))
    assert (reason is not None) == (number != errno.EIO)
    assert CANARY not in str(reason)


def test_a_failure_that_follows_a_memory_error_keeps_its_own_exit() -> None:
    later = RuntimeError(CANARY)
    later.__cause__ = MemoryError()
    assert not is_out_of_memory(later)
