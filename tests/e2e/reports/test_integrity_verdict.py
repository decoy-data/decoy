"""`report integrity`: the last line and the exit code say what happened to the rows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS

runner = CliRunner(env={"COLUMNS": "200"})

SOURCE = "k,amount\nqamark1,1\nqamark2,2\nqamark3,3\n"
MASKED = "k,amount\nREDACTED,1\nREDACTED,2\nREDACTED,3\n"


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    Path("in.csv").write_text(SOURCE, encoding="utf-8")
    source = {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
    columns = [{"name": "k", "strategy": "redact"}, {"name": "amount", "strategy": "passthrough"}]
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": source},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "m.csv"}},
    }
    Path("p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def _check(output: str, *args: str) -> Any:
    Path("m.csv").write_text(output, encoding="utf-8")
    return runner.invoke(app, ["report", "integrity", "m.csv", "--source", "in.csv", *args])


def _last(result: Any) -> str:
    return result.stdout.strip().splitlines()[-1]


CONFIGS = pytest.mark.parametrize("config", [[], ["--config", "p.yaml"]], ids=["bare", "config"])


@CONFIGS
def test_an_output_that_lost_every_row_fails(config: list[str]) -> None:
    result = _check("k,amount\n", *config)
    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "no rows" in result.output and "source has 3" in result.output
    assert _last(result).startswith("FINDINGS")
    document = json.loads(_check("k,amount\n", *config, "--json").stdout)
    assert document["status"] == "findings" and document["report"]["fail_count"] >= 1
    assert document["report"]["row_counts"] == {"source": 3, "output": 0}


@CONFIGS
@pytest.mark.parametrize(
    ("output", "rows"),
    [("k,amount\nREDACTED,1\n", 1), (MASKED + "REDACTED,3\n", 4)],
    ids=["fewer", "more"],
)
def test_another_row_count_is_said_in_the_last_line(
    config: list[str], output: str, rows: int
) -> None:
    result = _check(output, *config)
    assert result.exit_code == 0, result.output
    last = _last(result)
    assert last.startswith("WARNING"), result.output
    assert f"source has 3 rows, output has {rows}" in last
    assert "OK" not in result.stdout


@CONFIGS
def test_the_same_row_count_reads_as_before(config: list[str]) -> None:
    result = _check(MASKED, *config)
    assert result.exit_code == 0, result.output
    assert _last(result) == "OK no fail or error findings."
    assert "row_counts" not in json.loads(_check(MASKED, *config, "--json").stdout)["report"]


def test_a_passthrough_column_is_called_not_compared() -> None:
    changed = "k,amount\nREDACTED,999\nREDACTED,999\nREDACTED,999\n"
    result = _check(changed, "--config", "p.yaml")
    assert result.exit_code == 0, result.output
    assert "1 passthrough column not compared with the source." in result.stdout
    report = json.loads(_check(changed, "--config", "p.yaml", "--json").stdout)["report"]
    (finding,) = [f for f in report["policy_validation"] if f["strategy"] == "passthrough"]
    assert finding["message"] == "strategy 'passthrough': not compared with the source."
    others = [f for f in report["policy_validation"] if f["strategy"] != "passthrough"]
    assert report["pass_count"] == len(others)


def test_an_empty_source_and_an_empty_output_pass() -> None:
    Path("in.csv").write_text("k,amount\n", encoding="utf-8")
    result = _check("k,amount\n")
    assert result.exit_code == 0, result.output
    assert _last(result) == "OK no fail or error findings."
