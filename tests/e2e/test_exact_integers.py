"""Integers above 2**53 stay exact across the API return, `unmask` and `detokenize`.

Plain `Table.to_pandas()` and `pd.read_parquet` turn an `int64` column that holds a null into
`float64`, so 2**53 + 1 reads back as 2**53. Engine 0.28.19 keeps such integers exact; the CLI has
to use the engine's conversion at every point where it turns Arrow into pandas and back.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytest.importorskip("cryptography")
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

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


def _assert_exact(path: Path) -> None:
    table = pq.read_table(path)
    source = pq.read_table(path.parent / "in.parquet")
    assert table.schema.field("id").type == pa.int64()
    assert table.column("id").to_pylist() == IDS
    assert table.column("nested").to_pylist() == NESTED
    for name in ("id", "nested"):
        assert table.column(name).equals(source.column(name)), name


def test_mask_returns_exact_integers_for_a_masked_table(tmp_path: Path) -> None:
    cfg = _config(tmp_path, {"name": "email", "strategy": "hash", "namespace": "e"})
    frame = decoy.mask(config=yaml.safe_load(cfg.read_text()), native=False)
    assert int(frame["id"].iloc[0]) == BIG
    assert frame["id"].isna().tolist() == [False, True, False]
    assert list(frame["nested"].iloc[0]) == NESTED[0]


def test_unmask_keeps_an_untouched_integer_column_exact(tmp_path: Path) -> None:
    cfg = _config(
        tmp_path,
        {
            "name": "ssn",
            "strategy": "fpe",
            "namespace": "ssn_identity",
            "provider_config": {"charset": "digits"},
        },
    )
    assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
    out = tmp_path / "unmasked.parquet"
    result = runner.invoke(app, ["unmask", str(cfg), str(tmp_path / "out.parquet"), "-o", str(out)])
    assert result.exit_code == 0, result.output
    _assert_exact(out)


def test_detokenize_keeps_an_untouched_integer_column_exact(tmp_path: Path) -> None:
    cfg = _config(tmp_path, {"name": "email", "strategy": "tokenize", "namespace": "p.email"})
    vault = tmp_path / "tokens.db"
    assert runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)]).exit_code == 0
    out = tmp_path / "recovered.parquet"
    args = ["detokenize", str(cfg), str(tmp_path / "out.parquet"), "--vault", str(vault)]
    result = runner.invoke(app, [*args, "-o", str(out)])
    assert result.exit_code == 0, result.output
    _assert_exact(out)
    assert pq.read_table(out).column("email").to_pylist() == ["a@x.com", "b@x.com", "a@x.com"]


def _masked_with_a_stored_index(tmp_path: Path) -> Path:
    """The masked parquet rewritten by pandas with a named integer index, as pandas authors it."""
    from decoy_engine import generated_table_to_pandas

    masked = generated_table_to_pandas(pq.read_table(tmp_path / "out.parquet"))
    masked.index = pd.Index([101, 102, 103], name="row_id")
    path = tmp_path / "indexed.parquet"
    masked.to_parquet(path)
    return path


def _reverse(tmp_path: Path, command: str, cfg: Path, masked: Path) -> Path:
    out = tmp_path / f"{command}.parquet"
    args = [command, str(cfg), str(masked), "-o", str(out)]
    if command == "detokenize":
        args += ["--vault", str(tmp_path / "tokens.db")]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    return out


def _reversal_setup(tmp_path: Path, command: str) -> tuple[Path, list[str]]:
    if command == "detokenize":
        cfg = _config(tmp_path, {"name": "email", "strategy": "tokenize", "namespace": "p.email"})
        vault = tmp_path / "tokens.db"
        assert runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)]).exit_code == 0
    else:
        cfg = _config(
            tmp_path,
            {
                "name": "ssn",
                "strategy": "fpe",
                "namespace": "ssn_identity",
                "provider_config": {"charset": "digits"},
            },
        )
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
    return cfg, pq.read_table(tmp_path / "out.parquet").column_names


@pytest.mark.parametrize("command", ["unmask", "detokenize"])
def test_a_stored_pandas_index_is_not_published_as_a_column(tmp_path: Path, command: str) -> None:
    cfg, columns = _reversal_setup(tmp_path, command)
    masked = _masked_with_a_stored_index(tmp_path)
    published = pq.read_table(_reverse(tmp_path, command, cfg, masked))
    assert published.column_names == columns
    _assert_exact(tmp_path / f"{command}.parquet")


@pytest.mark.parametrize("command", ["unmask", "detokenize"])
def test_a_hive_style_parent_directory_adds_no_column(tmp_path: Path, command: str) -> None:
    cfg, columns = _reversal_setup(tmp_path, command)
    partition = tmp_path / "account=123"
    partition.mkdir()
    masked = partition / "masked.parquet"
    masked.write_bytes((tmp_path / "out.parquet").read_bytes())
    published = pq.read_table(_reverse(tmp_path, command, cfg, masked))
    assert published.column_names == columns


def _pandas_table(frame: pd.DataFrame) -> pa.Table:
    return pa.Table.from_pandas(frame)


def test_a_projected_file_with_a_stale_index_descriptor_still_reads(tmp_path: Path) -> None:
    from decoy.cli._sources import read_file

    frame = pd.DataFrame({"id": pd.array([BIG, None], dtype="Int64"), "row_id": [7, 8]})
    stored = _pandas_table(frame.set_index("row_id"))
    path = tmp_path / "projected.parquet"
    pq.write_table(stored.drop_columns(["row_id"]), path)
    got = read_file(path, "parquet", None, table="t")
    assert list(got.columns) == ["id"]
    assert got["id"].tolist()[0] == BIG


@pytest.mark.parametrize(
    "index",
    [
        pd.RangeIndex(2),
        pd.Index([10, 20]),
        pd.Index([10, 20], name="row_id"),
        pd.MultiIndex.from_tuples([(1, "a"), (2, "b")], names=["k", "s"]),
    ],
    ids=["range", "unnamed", "named", "multi"],
)
def test_exact_frame_keeps_the_index_and_every_non_integer_dtype(index: pd.Index) -> None:
    from decoy.cli._sources import exact_frame

    frame = pd.DataFrame(
        {
            "id": pd.array([BIG, None], dtype="Int64"),
            "flag": pd.array([None, None], dtype="boolean"),
            "name": ["a", "b"],
        },
        index=index,
    )
    table = _pandas_table(frame)
    got = exact_frame(table)
    assert list(got.columns) == ["id", "flag", "name"]
    # Every CLI write drops the index, so the stored one is removed at the read.
    assert got.index.equals(pd.RangeIndex(2))
    assert got["id"].tolist()[0] == BIG
    assert str(got["flag"].dtype) == "boolean"
    assert pa.Table.from_pandas(got, preserve_index=False).schema.field("flag").type == pa.bool_()


def test_a_data_column_labelled_like_the_stored_index_keeps_its_own_values() -> None:
    import json

    from decoy.cli._sources import exact_frame

    # The data field `x` carries the display label `row_id`, the physical name of the index.
    frame = pd.DataFrame({"x": pd.array([BIG, None], dtype="Int64")})
    frame.index = pd.Index([1, 2], name="row_id")
    table = _pandas_table(frame)
    meta = table.schema.pandas_metadata
    for column in meta["columns"]:
        if column["field_name"] == "x":
            column["name"] = "row_id"
    table = table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})
    got = exact_frame(table)
    assert len(got.columns) == 1
    values = got.iloc[:, 0].tolist()
    assert values[0] == BIG
    assert pd.isna(values[1])


def test_an_integer_dictionary_with_unsigned_codes_converts() -> None:
    from decoy.cli._sources import exact_frame

    codes = pa.array([0, None, 1], type=pa.uint64())
    column = pa.DictionaryArray.from_arrays(codes, pa.array([BIG, 3]))
    got = exact_frame(pa.table({"code": column}))
    assert len(got) == 3
