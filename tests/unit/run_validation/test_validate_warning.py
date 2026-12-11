"""V12: `decoy validate` warns when `leak_check` names a column it will not check."""

from __future__ import annotations

import json
from pathlib import Path

from tests.unit.run_validation._fixtures import write_job
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
ENV = {"COLUMNS": "200"}


def _named(column: str) -> dict:
    return {"name": "leak_check", "columns": {"customers": [column]}}


def test_validate_warns_once_for_a_kept_column_and_still_exits_0(tmp_path: Path) -> None:
    path = write_job(tmp_path, [_named("cc")])
    result = runner.invoke(app, ["validate", "config", str(path)], env=ENV)
    assert result.exit_code == 0, result.output
    assert result.output.count("customers.cc") == 1
    assert "keeps its source values" in result.output


def test_validate_json_carries_the_engine_warning_code(tmp_path: Path) -> None:
    path = write_job(tmp_path, [_named("cc")])
    result = runner.invoke(app, ["validate", "config", str(path), "--json"], env=ENV)
    assert result.exit_code == 0, result.output
    warnings = [m for m in json.loads(result.stdout)["messages"] if m["severity"] == "warning"]
    assert [w["code"] for w in warnings] == ["leak_check_column_not_checked"]


def test_a_transformed_column_does_not_warn(tmp_path: Path) -> None:
    path = write_job(tmp_path, [_named("email")])
    result = runner.invoke(app, ["validate", "config", str(path), "--json"], env=ENV)
    assert result.exit_code == 0, result.output
    assert [m for m in json.loads(result.stdout)["messages"] if m["severity"] == "warning"] == []


def test_the_default_scope_does_not_warn(tmp_path: Path) -> None:
    path = write_job(tmp_path, [{"name": "leak_check"}])
    result = runner.invoke(app, ["validate", "config", str(path), "--json"], env=ENV)
    assert [m for m in json.loads(result.stdout)["messages"] if m["severity"] == "warning"] == []
