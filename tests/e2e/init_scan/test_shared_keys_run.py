"""INIT-FK-KEYS C1a: a scaffold with shared keys keeps the join through a real `decoy run`.

Needs a real compiled native companion (ABI 5), so a companion-free CI skips the module
(`tests/e2e/test_run_native.py` does the same). Mutation M-C8: a scaffold that leaves one copy of
the key on `truncate` breaks the join assertion. M-C12: a scaffold that hashes a float key fails
the `_NOT_HASHABLE` assertion or the run.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._config_file import load_pipeline
from tests.e2e.init_scan.conftest import clear_marks, columns_of, hashed_namespace
from tests.keyed_secret import TEST_MASK_SECRET

pytestmark = [
    pytest.mark.skipif(
        importlib.util.find_spec("decoy_engine_native") is None,
        reason="needs a real compiled decoy-engine-native companion (none importable here)",
    ),
    pytest.mark.usefixtures("mask_secret"),
]

runner = CliRunner()


@pytest.fixture(autouse=True)
def _scaffold_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scaffold declares `env:DECOY_MASK_SECRET`, so the run reads that variable."""
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)


KINDS = ("decoy", "yaml")
LIKELY = "shared key with"
NOT_HASHABLE = "key stored as"
SUMMARY = "shared key group(s)"


def _text(result) -> str:
    return result.output + result.stderr


def _init(*args: str):
    return runner.invoke(app, ["init", *args, "--has-header"])


def _make_clean(path: Path) -> None:
    path.write_text(clear_marks(path.read_text(encoding="utf-8")), encoding="utf-8")


def _validate_and_run(work: Path, name: str) -> None:
    _make_clean(work / name)
    assert runner.invoke(app, ["validate", "config", name]).exit_code == 0
    ran = runner.invoke(app, ["run", name])
    assert ran.exit_code == 0, _text(ran)


def _write(path: Path, frame: pd.DataFrame) -> None:
    if path.suffix == ".csv":
        frame.to_csv(path, index=False)
    else:
        frame.to_parquet(path, index=False)


def _read(path: Path) -> pd.DataFrame:
    if path.suffix == ".csv":
        return pd.read_csv(path, dtype=str)
    return pd.read_parquet(path).astype(str)


def _masked(work: Path, source: str) -> Path:
    """The one masked copy of `source` anywhere under the working directory."""
    name = f"{Path(source).stem}.masked{Path(source).suffix}"
    (found,) = work.rglob(name)
    return found


def _customers(*, ints: bool) -> pd.DataFrame:
    ids = list(range(1, 31)) if ints else [f"C{i:03d}" for i in range(1, 31)]
    return pd.DataFrame({"customer_id": ids, "name": [f"name {i}" for i in range(1, 31)]})


def _orders(*, ints: bool) -> pd.DataFrame:
    keys = [i % 30 + 1 for i in range(1, 61)]
    return pd.DataFrame(
        {
            "order_id": [f"O{i:04d}" for i in range(1, 61)],
            "customer_id": keys if ints else [f"C{k:03d}" for k in keys],
            "paid": [f"{i}.5" for i in range(1, 61)],
        }
    )


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("customers", "orders", "ints"),
    [
        ("customers.csv", "orders.csv", False),
        ("customers.csv", "orders.parquet", False),
        ("customers.parquet", "orders.parquet", True),
    ],
    ids=["csv-text", "csv-and-parquet-text", "parquet-int"],
)
def test_the_masked_files_still_join(
    key_work: Path, kind: str, customers: str, orders: str, ints: bool
) -> None:
    _write(key_work / customers, _customers(ints=ints))
    _write(key_work / orders, _orders(ints=ints))
    result = _init(customers, orders, "-o", f"p.{kind}")
    assert result.exit_code == 0, _text(result)

    _validate_and_run(key_work, f"p.{kind}")

    src_c, src_o = _read(key_work / customers), _read(key_work / orders)
    out_c, out_o = _read(_masked(key_work, customers)), _read(_masked(key_work, orders))
    assert len(out_c) == len(src_c) and len(out_o) == len(src_o)
    key_c, key_o = out_c["customer_id"], out_o["customer_id"]
    assert (key_c != src_c["customer_id"]).all()
    assert key_c.is_unique
    assert set(key_o) <= set(key_c)
    by_source = dict(zip(src_c["customer_id"], key_c, strict=True))
    assert list(key_o) == [by_source[k] for k in src_o["customer_id"]]


@pytest.mark.parametrize("kind", KINDS)
def test_a_text_key_and_an_integer_key_form_a_group(key_work: Path, kind: str) -> None:
    """The run reads the integer key as text. The group is a suggestion from the names: here the
    two files hold different IDs."""
    _write(key_work / "customers.csv", _customers(ints=False))
    _write(key_work / "orders.parquet", _orders(ints=True))
    flags = ("customers.csv", "orders.parquet")
    counted = _init(*flags, "-o", f"p.{kind}", "--json")
    assert counted.exit_code == 0, _text(counted)
    assert json.loads(counted.stdout)["link_candidate_count"] == 1
    shown = _init(*flags, "-o", f"q.{kind}")
    assert SUMMARY in _text(shown)

    text = (key_work / f"p.{kind}").read_text(encoding="utf-8")
    columns = columns_of(kind, text)
    for table in ("customers", "orders"):
        entry, note = columns[(table, "customer_id")]
        assert hashed_namespace(kind, entry) == "customer_id"
        assert LIKELY in note, note
    sources = load_pipeline(key_work / f"p.{kind}").config["sources"]
    assert sources["orders"]["read_as_text"] == ["customer_id"]
    assert "read_as_text" not in sources["customers"]

    _validate_and_run(key_work, f"p.{kind}")


@pytest.mark.parametrize("kind", KINDS)
def test_a_float_key_is_not_hashed_and_the_run_succeeds(key_work: Path, kind: str) -> None:
    for name in ("a.parquet", "b.parquet"):
        pd.DataFrame({"account_id": [float(i) for i in range(1, 31)]}).to_parquet(
            key_work / name, index=False
        )
    counted = _init("a.parquet", "b.parquet", "-o", f"p.{kind}", "--json")
    assert counted.exit_code == 0, _text(counted)
    assert json.loads(counted.stdout)["link_candidate_count"] == 0
    assert SUMMARY not in _text(_init("a.parquet", "b.parquet", "-o", f"q.{kind}"))

    columns = columns_of(kind, (key_work / f"p.{kind}").read_text(encoding="utf-8"))
    for table in ("a", "b"):
        entry, note = columns[(table, "account_id")]
        assert hashed_namespace(kind, entry) is None
        assert note.startswith(NOT_HASHABLE), note
        assert "hash" not in (entry if isinstance(entry, str) else entry["strategy"])

    _make_clean(key_work / f"p.{kind}")
    assert runner.invoke(app, ["validate", "config", f"p.{kind}"]).exit_code == 0
    ran = runner.invoke(app, ["run", f"p.{kind}"])
    assert ran.exit_code == 0, _text(ran)
    assert "float_canonicalization_unsupported" not in _text(ran)
