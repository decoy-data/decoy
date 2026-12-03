"""The `--rows` preview shows its checks; a malformed `exempt` is a finding, not a crash."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from tests.keyed_secret import secret_env
from tests.unit.run_validation._fixtures import write_job
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
ENV = {"COLUMNS": "200", **secret_env()}


def test_a_preview_json_carries_the_validation_member(tmp_path: Path) -> None:
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {},
        "tables": [
            {
                "name": "t",
                "row_count": 100,
                "generate_columns": [{"name": "n", "type": "sequence", "start": 1, "step": 1}],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
        "validators": [
            {"name": "regex_match", "columns": {"t": ["n"]}, "params": {"pattern": "[0-9]+"}}
        ],
    }
    path = tmp_path / "gen.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(app, ["run", str(path), "--rows", "10", "--json"], env=ENV)
    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout)
    assert doc["preview"] is True
    assert [r["status"] for r in doc["validation"]["results"]] == ["passed"]


def test_a_malformed_exempt_is_a_config_finding_naming_the_key(tmp_path: Path) -> None:
    entry = {
        "name": "leak_check",
        "columns": {"customers": ["cc"]},
        "params": {"exempt": ["cc"]},
    }
    path = write_job(tmp_path, [entry])
    result = runner.invoke(app, ["validate", "config", str(path), "--json"], env=ENV)
    assert not isinstance(result.exception, AttributeError), result.exception
    assert result.exit_code == 1, result.output
    messages = json.loads(result.stdout)["messages"]
    assert any("params.exempt" in m["message"] for m in messages)


@pytest.mark.parametrize("exempt", [{"customers": [["cc"]]}, {"customers": [3]}])
def test_a_nested_or_non_string_exempt_item_is_a_config_finding(tmp_path: Path, exempt) -> None:
    entry = {"name": "leak_check", "columns": {"customers": ["cc"]}, "params": {"exempt": exempt}}
    path = write_job(tmp_path, [entry])
    for argv in (["validate", "config", str(path), "--json"], ["run", str(path), "--json"]):
        result = runner.invoke(app, argv, env=ENV)
        assert not isinstance(result.exception, (AttributeError, TypeError)), result.exception
        assert result.exit_code == 1, result.output
        assert "params.exempt" in result.stdout
