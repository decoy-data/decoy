"""DELIV BE0-C: the CLI refuses `delivery: best_effort` at config validation, in both file kinds.

Plan: docs/plans/2026-11-25-deliv-be0.md (decoy-engine), section 12. Every cell uses a source
path that does not exist, so a source-layer message would show up if the refusal came second.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from click.testing import Result
from tests.csv_sources import csv_source
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
CODE = "delivery_best_effort_unreleased"

_YAML = {
    "version": 2,
    "global_settings": {"seed": 3},
    "sources": {"t": csv_source("missing/in.csv")},
    "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
    "targets": {"t": {"type": "file", "format": "csv", "path": "out/t.csv"}},
}
_DECOY = """decoy 1

pipeline {
  seed 3
  delivery(best_effort)

  mask t from csv("missing/in.csv", header: true) to csv("out/t.csv") {
    code : redact
  }
}
"""


def _yaml(folder: Path, **top: object) -> Path:
    path = folder / "pipeline.yaml"
    path.write_text(yaml.safe_dump({**_YAML, **top}), encoding="utf-8")
    return path


def _decoy(folder: Path) -> Path:
    path = folder / "pipeline.decoy"
    path.write_text(_DECOY, encoding="utf-8")
    return path


def _best_effort(folder: Path, kind: str) -> Path:
    if kind == "decoy":
        return _decoy(folder)
    return _yaml(folder, delivery={"mode": "best_effort"})


def _nothing_written(folder: Path, config: Path) -> None:
    assert not (folder / "out").exists()
    assert sorted(p.name for p in folder.iterdir()) == [config.name]


@pytest.fixture(autouse=True)
def _in_a_fresh_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("kind", ["yaml", "decoy"])
def test_at6_the_config_refusal_comes_before_any_source_or_output(
    tmp_path: Path, command: str, kind: str
) -> None:
    config = _best_effort(tmp_path, kind)

    result = runner.invoke(app, [command, str(config), "--json"])

    assert result.exit_code == 1, result.output
    first = json.loads(result.output)["messages"][0] if command == "validate" else None
    if first is not None:
        assert first["code"] == CODE
        assert first["location"] == "delivery"
    else:
        assert CODE in result.output
    _nothing_written(tmp_path, config)


def test_at6_the_api_refuses_the_file_and_in_memory_data(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    from decoy.api import ConfigValidationError, mask

    config = _yaml(tmp_path, delivery={"mode": "best_effort"})
    with pytest.raises(ConfigValidationError, match=rf"\[{CODE}\]"):
        mask(config=config)

    staging = tmp_path_factory.mktemp("staging")
    frame = pd.DataFrame({"code": ["a", "b"]})
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TMPDIR", str(staging))
        with pytest.raises(ConfigValidationError, match=rf"\[{CODE}\]"):
            mask(data=frame, config=config)
    assert list(staging.iterdir()) == []
    _nothing_written(tmp_path, config)


def test_at9_strict_still_runs_and_reports_strict_delivery(tmp_path: Path) -> None:
    source = tmp_path / "in.csv"
    pd.DataFrame({"code": ["a", "b"]}).to_csv(source, index=False)
    config = _yaml(
        tmp_path,
        sources={"t": csv_source(source)},
        delivery={"mode": "strict"},
    )

    result = runner.invoke(app, ["run", str(config), "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["result"]["delivery"]["mode"] == "strict"


def _compile(config: Path, *extra: str) -> Result:
    return runner.invoke(
        app, ["validate", "compile", str(config), "--json", "--output", "plan.json", *extra]
    )


_SUBSET = {
    "seeds": [{"table": "t", "mode": "sample", "key_columns": ["code"], "count": 1}],
}


@pytest.mark.parametrize("with_subset", [False, True])
@pytest.mark.parametrize("unique_column", [False, True])
def test_at11_compile_refuses_best_effort_before_anything_else(
    tmp_path: Path, with_subset: bool, unique_column: bool
) -> None:
    # `unique_column` would reach the no-profile refusal if the guard ran later (M-11).
    table = {"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}
    if unique_column:
        table["columns"][0] = {
            "name": "code",
            "strategy": "faker",
            "provider": "person_name",
            "cardinality_mode": "unique",
        }
    top: dict[str, Any] = {"delivery": {"mode": "best_effort"}, "tables": [table]}
    if with_subset:
        top["subset"] = _SUBSET
    config = _yaml(tmp_path, **top)

    result = _compile(config)

    assert result.exit_code == 1, result.output
    body = json.loads(result.output)
    assert (body["code"], body["location"]) == (CODE, "delivery")
    assert not (tmp_path / "plan.json").exists()


def test_at11_preflight_reports_the_code_on_the_schema_check(tmp_path: Path) -> None:
    config = _yaml(tmp_path, delivery={"mode": "best_effort"})

    result = runner.invoke(app, ["validate", "preflight", str(config), "--json"])

    assert result.exit_code == 1, result.output
    checks = json.loads(result.output)["checks"]
    field = next(c for c in checks if c["name"] == "schema.field")
    assert (field["code"], field["location"]) == (CODE, "delivery")
