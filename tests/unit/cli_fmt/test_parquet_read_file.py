"""The CLI's Parquet file read: one file, every integer exact."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from decoy.cli._sources import read_file


def test_a_key_value_parent_folder_adds_no_column(tmp_path: Path) -> None:
    # A path read lets some PyArrow versions treat `tenant=west/` as a Hive partition.
    path = tmp_path / "tenant=west" / "input.parquet"
    path.parent.mkdir()
    pq.write_table(pa.table({"n": [1, 2]}), path)
    assert read_file(path, "parquet", None, table="t").columns.tolist() == ["n"]


def test_a_large_integer_beside_a_null_stays_exact(tmp_path: Path) -> None:
    path = tmp_path / "input.parquet"
    pq.write_table(pa.table({"n": pa.array([2**53 + 1, None], type=pa.int64())}), path)
    frame = read_file(path, "parquet", None, table="t")
    assert int(frame["n"].iloc[0]) == 2**53 + 1
    assert frame["n"].isna().iloc[1]
