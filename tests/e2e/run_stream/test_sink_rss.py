"""AT-S1b: a streamed sink run's peak memory does not grow with the row count.

A measurement cell, not a CI lane: it runs only with `DECOY_RUN_STREAM_PERF=1`, serially, on
Linux (`VMRUN_LINUX=1 vm-run cli . 'DECOY_RUN_STREAM_PERF=1 $PY -m pytest
tests/e2e/run_stream/test_sink_rss.py -s'`). One table of 4M and of 8M rows runs in a fresh
process with the sink and, as the control, without it, at the same chunk size.

* Preconditions: each sink run streamed the table and got no resident output; each control got
  a resident output of exactly the source's row count.
* Bound: the sink's peak at 8M minus its peak at 4M stays within `RSS_GROWTH_MAX`, a fraction of
  the Arrow size of the 4M rows; the control's growth must exceed that size.

The peak is the heap (`RssAnon`), not `ru_maxrss`. Delivery hashes each output file through an
mmap (engine `publication/_members.py::_digest`), so `ru_maxrss` also counts the output's
file-backed pages, which grow with the file and are not the sink's memory. On 2026-12-05 the
sink run's `ru_maxrss` rose 0.82 GiB from 4M to 8M rows while the memory inside `run_pipeline`
stayed at 1.59 GiB at both sizes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tests.csv_sources import file_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

pytestmark = [
    pytest.mark.skipif(
        os.environ.get("DECOY_RUN_STREAM_PERF") != "1", reason="VM measurement cell"
    ),
    pytest.mark.skipif(sys.platform != "linux", reason="peak RSS is read in KiB on Linux"),
    pytest.mark.timeout(3600),
    # A peak-memory reading is only valid on a quiet host (the gate's serial pass).
    pytest.mark.serial,
]

_DRIVER = Path(__file__).with_name("_sink_rss_driver.py")
SMALL, LARGE = 4_000_000, 8_000_000
BLOCK = 250_000
PAD_COLUMNS = 4
# Calibrated on the Dell (dell-5820-dev, 2026-12-05, two runs): the sink's 8M-minus-4M heap growth
# was 41 MiB and 56 MiB, the control's 0.79 and 0.87 GiB. The bound sits above the sink's noise
# and under the 4M rows' Arrow size / 8, so a writer that buffers the table fails it.
RSS_GROWTH_MAX_KIB = 80 * 1024
TABLE = "people"


def _write_source(path: Path, rows: int) -> int:
    """A Parquet file of `rows` rows written block by block; returns the 4M-row Arrow size scale."""
    writer: pq.ParquetWriter | None = None
    total = 0
    for start in range(0, rows, BLOCK):
        ids = np.arange(start, min(start + BLOCK, rows))
        text = ids.astype(str)
        columns: dict[str, Any] = {
            "id": ids,
            "email": np.char.add("user", text),
            **{f"pad{i}": np.char.add(f"padding-text-{i}-" * 2, text) for i in range(PAD_COLUMNS)},
        }
        block = pa.table(columns)
        total += block.nbytes
        writer = writer or pq.ParquetWriter(path, block.schema, compression="zstd")
        writer.write_table(block, row_group_size=BLOCK)
    assert writer is not None
    writer.close()
    return total


def _project(root: Path, source: Path) -> Path:
    (root / "pipelines" / "p").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    columns = [{"name": "id", "strategy": "passthrough"}]
    columns.append({"name": "email", "strategy": "hash", "namespace": "em"})
    columns += [{"name": f"pad{i}", "strategy": "passthrough"} for i in range(PAD_COLUMNS)]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {TABLE: file_source(source, "parquet")},
        "tables": [{"name": TABLE, "columns": columns}],
        "targets": {TABLE: {"type": "file", "format": "csv", "path": "people.csv"}},
    }
    yml = root / "pipelines" / "p" / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _measure(yml: Path, mode: str) -> dict[str, Any]:
    done = subprocess.run(
        [sys.executable, str(_DRIVER), str(yml), mode],
        capture_output=True,
        text=True,
        env={**os.environ, **secret_env()},
        timeout=3000,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_sink_peak_does_not_grow_with_the_row_count(tmp_path: Path) -> None:
    peaks: dict[tuple[int, str], int] = {}
    totals: dict[tuple[int, str], int] = {}
    scale = 0
    for rows in (SMALL, LARGE):
        base = tmp_path / str(rows)
        base.mkdir()
        source = base / "people.parquet"
        size = _write_source(source, rows)
        scale = size if rows == SMALL else scale
        for mode in ("sink", "nosink"):
            got = _measure(_project(base / mode, source), mode)
            assert got["exit"] == 0, got
            if mode == "sink":
                assert got["streamed"] == [TABLE] and got["output_rows"] == {}, got
                assert got["sink"] == "used", got
            else:
                assert got["output_rows"] == {TABLE: rows}, got
                assert got["sink"] != "used", got
            peaks[(rows, mode)] = got["peak_anon"]
            totals[(rows, mode)] = got["peak_rss"]
    sys.stderr.write(
        f"\nAT-S1b anon peaks (KiB): {peaks} | ru_maxrss (KiB): {totals} "
        f"| 4M Arrow {scale // 1024} KiB\n"
    )
    sink_growth = peaks[(LARGE, "sink")] - peaks[(SMALL, "sink")]
    control_growth = peaks[(LARGE, "nosink")] - peaks[(SMALL, "nosink")]
    assert RSS_GROWTH_MAX_KIB * 8 <= scale // 1024, "the row width is too small for the bound"
    assert control_growth > scale // 1024, "the control must grow with the rows (sanity)"
    assert sink_growth <= RSS_GROWTH_MAX_KIB, f"sink grew {sink_growth} KiB"
