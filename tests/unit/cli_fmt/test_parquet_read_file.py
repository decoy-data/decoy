"""The CLI's Parquet file read: one file, every integer exact."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy.cli._sources import read_file, read_source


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


def test_a_source_read_gives_the_declared_column_as_text(tmp_path: Path) -> None:
    folder = tmp_path / "tenant=west"
    folder.mkdir()
    ids = pa.array([2**53 + 1, None], type=pa.int64())
    pq.write_table(pa.table({"id": ids, "n": [1, 2]}), folder / "input.parquet")
    source = {"type": "file", "format": "parquet", "path": "tenant=west/input.parquet"}
    plain = read_source("t", source, tmp_path)
    assert plain.schema.names == ["id", "n"] and plain["id"].type == pa.int64()
    table = read_source("t", {**source, "read_as_text": ["id"]}, tmp_path)
    assert table.to_pydict() == {"id": [str(2**53 + 1), None], "n": [1, 2]}


def test_a_folder_is_not_read_as_one_output_file(tmp_path: Path) -> None:
    folder = tmp_path / "out.parquet"
    folder.mkdir()
    pq.write_table(pa.table({"n": [1]}), folder / "part-0.parquet")
    with pytest.raises(OSError, match="regular file"):
        read_file(folder, "parquet", None, table="t")
