"""`decoy init` then `decoy run`: one ID in a Parquet file and in a CSV file gets one masked value.

The Parquet file stores the ID as an integer and a CSV cell is text, so `init` writes
`read_as_text` in the Parquet source.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy.cli.io import split_namespace_warnings
from tests.e2e.init_scan.conftest import clear_marks
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()
IDS = [7000001 + 13 * i for i in range(900)]


@pytest.fixture
def two_types(key_work: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """a.parquet holds each customer once, b.csv holds one order for each customer."""
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    customers = pa.table({"cust_id": IDS, "age": [i % 60 for i in range(900)]})
    pq.write_table(customers, key_work / "a.parquet")
    orders = pa.table({"cust_id": IDS[::-1], "amount": list(range(900))})
    pacsv.write_csv(orders, key_work / "b.csv")
    return key_work


def _decoy(*args: str) -> str:
    result = runner.invoke(app, list(args), input="")
    assert result.exit_code == 0, result.output + result.stderr
    return result.output


def _init(folder: Path, name: str, *files: str) -> str:
    """The scaffold text, with its review marks cleared as a user does after a look."""
    _decoy("init", *files, "--has-header", "-o", name)
    text = clear_marks((folder / name).read_text(encoding="utf-8"))
    (folder / name).write_text(text, encoding="utf-8")
    return text


def _masked(folder: Path, config: str, *flags: str) -> dict[str, list[str]]:
    """The masked `cust_id` of each file that a run of `config` just wrote."""
    before = set(folder.rglob("*.masked.*"))
    _decoy("run", config, *flags)
    out = {}
    for path in set(folder.rglob("*.masked.*")) - before:
        read = pq.read_table if path.suffix == ".parquet" else pacsv.read_csv
        out[path.name.split(".")[0]] = [str(v) for v in read(path)["cust_id"].to_pylist()]
    return out


@pytest.mark.parametrize("suffix", ["decoy", "yaml"])
def test_every_row_joins_after_init_and_run(two_types: Path, suffix: str) -> None:
    name = f"both.{suffix}"
    text = _init(two_types, name, "a.parquet", "b.csv")
    assert "read_as_text" in text and "read as text" in text
    assert load_pipeline(two_types / name).config["sources"]["a"]["read_as_text"] == ["cust_id"]
    _decoy("validate", "config", name)
    masked = _masked(two_types, name)
    assert masked["b"] == masked["a"][::-1]
    assert len(set(masked["a"])) == len(IDS) and not set(masked["a"]) & {str(i) for i in IDS}


def test_two_separate_configs_join_too(two_types: Path) -> None:
    _init(two_types, "a.decoy", "a.parquet")
    _init(two_types, "b.decoy", "b.csv")
    first, second = _masked(two_types, "a.decoy"), _masked(two_types, "b.decoy")
    assert second["b"] == first["a"][::-1]


def test_a_chunked_run_gives_the_same_values(two_types: Path) -> None:
    _init(two_types, "a.decoy", "a.parquet")
    whole = _masked(two_types, "a.decoy")
    assert _masked(two_types, "a.decoy", "--chunked") == whole


@pytest.mark.parametrize("given", ["path", "table", "frame"])
def test_mask_with_data_keeps_the_declaration(two_types: Path, given: str) -> None:
    _init(two_types, "both.decoy", "a.parquet", "b.csv")
    table = pq.read_table(two_types / "a.parquet")
    data = {"path": two_types / "a.parquet", "table": table, "frame": table.to_pandas()}[given]
    out = decoy.mask({"a": data}, two_types / "both.decoy")
    assert list(out["b"]["cust_id"]) == list(out["a"]["cust_id"])[::-1]
    assert list(out["a"]["cust_id"]) == _masked(two_types, "both.decoy")["a"]


@pytest.mark.parametrize("flags", [(), ("--chunked",)])
def test_a_duckdb_source_keeps_the_declaration(two_types: Path, flags: tuple[str, ...]) -> None:
    import duckdb

    _init(two_types, "a.decoy", "a.parquet")
    with duckdb.connect(str(two_types / "shop.duckdb")) as shop:
        shop.execute(f"CREATE TABLE a AS SELECT * FROM '{two_types / 'a.parquet'}'")
    expected = _masked(two_types, "a.decoy")
    assert _masked(two_types, "a.decoy", "--duckdb-source", "a=shop.duckdb", *flags) == expected


def _numbers_for_orders(folder: Path) -> pd.DataFrame:
    """A scaffold over both files, and `b.csv` read as pandas does by itself: the IDs are integers."""
    _init(folder, "both.decoy", "a.parquet", "b.csv")
    return pd.read_csv(folder / "b.csv")


def test_mask_warns_when_handed_over_ids_are_numbers(two_types: Path) -> None:
    """The table is not converted. The warning names both columns, because the IDs do not join."""
    orders = _numbers_for_orders(two_types)
    with pytest.warns(UserWarning, match=r"column cust_id of table b holds numbers") as shown:
        out = decoy.mask({"b": orders}, two_types / "both.decoy")
    (text,) = [str(w.message) for w in shown if "holds numbers" in str(w.message)]
    assert "column cust_id of table a holds text" in text and "as text" in text
    assert not set(out["a"]["cust_id"]) & set(out["b"]["cust_id"])
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        joined = decoy.mask({"b": orders.astype({"cust_id": str})}, two_types / "both.decoy")
    assert list(joined["b"]["cust_id"]) == list(joined["a"]["cust_id"])[::-1]


@pytest.mark.parametrize("flags", [(), ("--chunked",)])
def test_a_run_warns_when_duckdb_ids_are_numbers(two_types: Path, flags: tuple[str, ...]) -> None:
    import duckdb

    orders = _numbers_for_orders(two_types)
    with duckdb.connect(str(two_types / "shop.duckdb")) as shop:
        shop.register("orders", orders)
        shop.execute("CREATE TABLE b AS SELECT * FROM orders")
    args = ("run", "both.decoy", "--duckdb-source", "b=shop.duckdb", *flags)
    result = runner.invoke(app, [*args, "--json"])
    assert result.exit_code == 0, result.output
    shown = json.loads(result.stdout)["warnings"]
    (found,) = [w for w in shown if w["code"] == "namespace_key_types_differ"]
    assert (found["table"], found["column"]) == ("b", "cust_id")
    assert "column cust_id of table a holds text" in found["message"]
    human = runner.invoke(app, list(args))
    assert "column cust_id of table b holds numbers" in " ".join(
        (human.output + human.stderr).split()
    )


def test_a_refused_name_is_in_no_part_of_the_warning(tmp_path: Path) -> None:
    """The display rule refuses a name with a space, so the text withholds it and the member is
    left out."""
    pq.write_table(pa.table({"cust id": [7]}), tmp_path / "a.parquet")
    pacsv.write_csv(pa.table({"cust_id": [7]}), tmp_path / "b.csv")
    keyed = {"strategy": "hash", "namespace": "k"}
    config = {
        "sources": {
            "a": {"type": "file", "format": "parquet", "path": "a.parquet"},
            "b": {"type": "file", "format": "csv", "path": "b.csv", "has_header": True},
        },
        "tables": [
            {"name": "a", "columns": [{"name": "cust id", **keyed}]},
            {"name": "b", "columns": [{"name": "cust_id", **keyed}]},
        ],
    }
    (found,) = split_namespace_warnings(config, tmp_path)
    assert found["table"] == "a" and "column" not in found
    assert "<withheld> of table a" in found["message"] and "cust id" not in str(found)
