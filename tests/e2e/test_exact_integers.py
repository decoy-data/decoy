"""Integers above 2**53 stay exact in the frames `decoy.mask()` returns.

Plain `Table.to_pandas()` turns an `int64` column that holds a null into `float64`, so 2**53 + 1
reads back as 2**53. Engine 0.28.19 keeps such integers exact, and `decoy.mask()` converts its
outputs through the engine.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

import decoy
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytest.importorskip("cryptography")
pytestmark = pytest.mark.usefixtures("mask_secret")

BIG = 2**53 + 1
IDS = [BIG, None, 5]
NESTED = [[BIG, None], [2, 3], None]


def _source(tmp_path: Path) -> Path:
    path = tmp_path / "in.parquet"
    table = pa.table(
        {
            "id": pa.array(IDS, pa.int64()),
            "nested": pa.array(NESTED, pa.list_(pa.int64())),
            "email": pa.array(["a@x.com", "b@x.com", "a@x.com"]),
            "ssn": pa.array(["123-45-6789", "987-65-4321", "111-22-3333"]),
        }
    )
    pq.write_table(table, path)
    return path


def _config(tmp_path: Path, column: dict) -> Path:
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(_source(tmp_path))}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "nested", "strategy": "passthrough"},
                    *[
                        {"name": name, "strategy": "passthrough"}
                        for name in ("email", "ssn")
                        if name != column["name"]
                    ],
                    column,
                ],
            }
        ],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def test_mask_returns_exact_integers_for_a_masked_table(tmp_path: Path) -> None:
    cfg = _config(tmp_path, {"name": "email", "strategy": "hash", "namespace": "e"})
    frame = decoy.mask(config=yaml.safe_load(cfg.read_text()), native=False)
    assert int(frame["id"].iloc[0]) == BIG
    assert frame["id"].isna().tolist() == [False, True, False]
    assert list(frame["nested"].iloc[0]) == NESTED[0]


def test_an_integer_dictionary_with_unsigned_codes_converts() -> None:
    from decoy.cli._sources import exact_frame

    codes = pa.array([0, None, 1], type=pa.uint64())
    column = pa.DictionaryArray.from_arrays(codes, pa.array([BIG, 3]))
    got = exact_frame(pa.table({"code": column}))
    assert len(got) == 3
