"""`validate compile --explain` gives each generate column its parameters and rationale."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner(env={"COLUMNS": "200"})

_PIPELINE = (
    'decoy 1\npipeline {\n  generate c rows 5 to csv("c.csv") {\n'
    "    id = sequence(1)\n    tier = categorical({Zebra: 0.5, Yak: 0.5})\n  }\n}\n"
)


def test_generate_columns_show_parameter_names_and_rationale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("g.decoy").write_text(_PIPELINE, encoding="utf-8")
    args = ["validate", "compile", "g.decoy", "--explain"]
    doc = json.loads(runner.invoke(app, [*args, "--json"]).stdout)
    columns = {c["name"]: c for c in doc["generation"]["tables"][0]["columns"]}
    assert "categories" in columns["tier"]["params"]
    assert columns["tier"]["rationale"] == "declared in pipeline config"
    human = runner.invoke(app, args).stdout
    assert "Parameters" in human and "categories" in human
    assert "declared in pipeline config" in human
    # Parameter names only: a category list is data from the config.
    assert "Zebra" not in human + json.dumps(doc)
