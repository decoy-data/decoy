"""Issue 57: `decoy init FILE` then `decoy run`, with no hand edits, keeps keys usable."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "3c" * 32)


def _init_and_run(name: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Write `name`.csv, scaffold it, run the scaffold and read what it wrote."""
    frame.to_csv(f"{name}.csv", index=False)
    pipeline = f"{name}.yaml"
    for args in (
        ["init", f"{name}.csv", "--has-header", "-o", pipeline],
        ["run", pipeline, "--json"],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    out = pd.read_csv(written["path"], dtype=str, keep_default_na=False)
    assert len(out) == len(frame)
    return out


def _five_digits(count: int, seed: int) -> list[str]:
    return [str(n) for n in random.Random(seed).sample(range(10000, 100000), count)]


UNIQUE_KEYS = {
    "order_number": lambda: _five_digits(2000, 57),
    "salary": lambda: [str(n) for n in random.Random(58).sample(range(30000, 100000), 2000)],
    "code": lambda: [f"B{n}" for n in range(1001, 3001)],
}


@pytest.mark.parametrize("column", UNIQUE_KEYS)
def test_unique_values_stay_unique_and_all_change(column: str):
    """2,000 unique values give 2,000 distinct outputs, none equal to its source."""
    source = pd.DataFrame({column: UNIQUE_KEYS[column]()})
    source["status"] = [("open", "paid", "sent")[i % 3] for i in range(len(source))]
    out = _init_and_run("table", source)
    distinct = out[column].nunique()
    unchanged = int((out[column] == source[column]).sum())
    assert (distinct, unchanged) == (2000, 0), f"{distinct} distinct, {unchanged} unchanged"


@pytest.mark.parametrize(
    ("column", "parent", "child", "ids"),
    [
        ("customer_id", "customers", "orders", _five_digits(500, 59)),
        ("part_id", "parts", "lines", [f"P{n:06d}" for n in range(2000)]),
    ],
    ids=["five-digit", "text"],
)
def test_two_files_still_join(column: str, parent: str, child: str, ids: list[str]):
    """Each file scaffolded on its own, same secret: every row still finds its parent."""
    rng = random.Random(60)
    keys = pd.DataFrame({column: ids, "tier": [rng.choice("abc") for _ in ids]})
    refs = [rng.choice(ids) for _ in range(5000)]
    rows = pd.DataFrame({column: refs, "state": [rng.choice("xy") for _ in refs]})
    keys_out = _init_and_run(parent, keys)
    rows_out = _init_and_run(child, rows)
    distinct = keys_out[column].nunique()
    masked = dict(zip(keys[column], keys_out[column], strict=True))
    lost = sum(masked[old] != new for old, new in zip(refs, rows_out[column], strict=True))
    unchanged = int((keys_out[column] == keys[column]).sum())
    assert (distinct, lost, unchanged) == (len(ids), 0, 0), (
        f"{distinct} of {len(ids)} distinct, {lost} rows lost their parent, {unchanged} unchanged"
    )


@pytest.mark.parametrize("column", ["zip", "postal_code"])
def test_zip_columns_are_recognised_and_masked(column: str):
    """A column named zip or postal_code is scaffolded as a ZIP and no cell stays in the clear."""
    rng = random.Random(61)
    pool = [f"{n:05d}" for n in rng.sample(range(10001, 99000), 300)]
    source = pd.DataFrame({column: [rng.choice(pool) for _ in range(1000)]})
    out = _init_and_run("places", source)
    scaffold = Path("places.yaml").read_text()
    rule = re.search(rf"- name: {column}\b(.*?)(?=- name:|^targets:)", scaffold, re.S | re.M)
    assert rule and "zip" in rule.group(1).lower(), "the scaffold does not call the column a ZIP"
    clear = int((out[column] == source[column]).sum())
    assert clear == 0, f"{clear} of {len(source)} ZIP codes are in the clear"


def test_five_digit_column_with_a_bare_name_leaves_no_value_in_place():
    """A 5-digit column whose name says nothing keeps no source value in its cell."""
    rng = random.Random(62)
    pool = _five_digits(300, 63)
    source = pd.DataFrame({"f7": [rng.choice(pool) for _ in range(5000)]})
    out = _init_and_run("sheet", source)
    clear = int((out["f7"] == source["f7"]).sum())
    assert clear == 0, f"{clear} of {len(source)} values stayed in their cell"
