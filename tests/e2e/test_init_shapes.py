"""COLUMN-SHAPE-RULE C3: `decoy init` writes a date declaration only for text sources.

A text date column gets `as date("<format>")` under the `?` review mark. A typed date column
(Parquet) gets no `as`, because there is nothing to parse. The YAML twin carries `date_format`
for text only. Each test names the mutation that turns it red.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()
US_FORMAT = "%m/%d/%Y"


def _init(*args: str):
    return runner.invoke(app, ["init", *args])


def _dob_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip().startswith("dob") and "date_shift" in ln]
    assert len(lines) == 1, text
    return lines[0]


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def csv_dates(workdir: Path) -> Path:
    path = workdir / "people.csv"
    days = [f"{1 + i % 12:02d}/{1 + i % 28:02d}/19{70 + i % 30}" for i in range(60)]
    path.write_text("dob\n" + "\n".join(days) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def parquet_dates(workdir: Path) -> Path:
    path = workdir / "people.parquet"
    frame = pd.DataFrame({"dob": pd.date_range("1970-01-01", periods=60, freq="37D")})
    frame["dob"] = frame["dob"].dt.date
    frame.to_parquet(path)
    return path


def test_csv_init_writes_as_date_under_review_mark(csv_dates: Path, workdir: Path) -> None:
    """Mutation: drop the `as` clause from the converter output."""
    assert _init("people.csv", "--has-header", "-o", "p.decoy").exit_code == 0

    line = _dob_line((workdir / "p.decoy").read_text(encoding="utf-8"))
    assert f'as date("{US_FORMAT}")' in line
    assert line.endswith(" ?")


def test_parquet_init_writes_no_as(parquet_dates: Path, workdir: Path) -> None:
    """Mutation: write `as date(...)` for Parquet dates too."""
    assert _init("people.parquet", "-o", "p.decoy").exit_code == 0

    line = _dob_line((workdir / "p.decoy").read_text(encoding="utf-8"))
    assert " as " not in line
    assert line.endswith(" ?")


def test_run_refuses_until_mark_removed_then_runs(
    csv_dates: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: let `decoy run` accept a program that still holds a `?`."""
    assert _init("people.csv", "--has-header", "-o", "p.decoy").exit_code == 0
    path = workdir / "p.decoy"

    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    refused = runner.invoke(app, ["run", "p.decoy"])
    assert refused.exit_code != 0
    assert "has not been reviewed" in refused.output + refused.stderr
    assert not list(workdir.rglob("*.masked.csv"))

    text = path.read_text(encoding="utf-8")
    cleared = "\n".join(
        ln if ln.lstrip().startswith("#") else re.sub(r" \?$", "", ln) for ln in text.splitlines()
    )
    path.write_text(cleared + "\n", encoding="utf-8")
    ran = runner.invoke(app, ["run", "p.decoy"])
    assert ran.exit_code == 0, ran.output + ran.stderr
    assert {p.name for p in workdir.rglob("*.masked.csv")} == {"people.masked.csv"}


def test_yaml_init_unchanged_for_csv(csv_dates: Path, parquet_dates: Path, workdir: Path) -> None:
    """Mutation: write `date_format` for the Parquet date, or drop it for the CSV one."""
    csv = yaml.safe_load(_init("people.csv", "--has-header", "-o", "-", "--yaml").stdout)
    typed = yaml.safe_load(_init("people.parquet", "-o", "-", "--yaml").stdout)

    csv_col = csv["tables"][0]["columns"][0]
    typed_col = typed["tables"][0]["columns"][0]
    assert csv_col["provider_config"]["date_format"] == US_FORMAT
    assert typed_col["strategy"] == "date_shift"
    assert "date_format" not in typed_col.get("provider_config", {})
