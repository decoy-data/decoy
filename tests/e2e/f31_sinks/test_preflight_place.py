"""AC1d: a preflight location is the accepted part of the engine's path, never a config value.

The canary rides in the dotted `path` of the exception, in the place where the engine puts a
config value. Each case asserts the canary is absent from `--json` and the human report and that
the location keeps the part of the path the config declares.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

CANARY = "DECOY_CANARY_F31_9M3T"
runner = CliRunner()


def _config(tmp_path: Path) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [{"name": "email", "strategy": "redact"}],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _estimate_raises(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    import decoy_engine.execution as engine_execution

    def boom(*_a: object, **_k: object) -> None:
        raise exc

    monkeypatch.setattr(engine_execution, "estimate_job_capacity", boom)


def _row(result: Result, name: str) -> dict[str, object]:
    assert CANARY not in result.output
    return next(c for c in json.loads(result.output)["checks"] if c["name"] == name)


def test_a_declared_column_path_with_a_config_value_is_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import PipelineValidationError

    path = f"tables[0].columns[0].fpe_join_group.{CANARY}"
    _estimate_raises(monkeypatch, PipelineValidationError("m", path=path, code="source_file.x"))
    config = _config(tmp_path)
    as_json = runner.invoke(app, ["validate", "preflight", str(config), "--json"])
    location = _row(as_json, "source.declared_columns")["location"]
    assert isinstance(location, str) and location.startswith("tables[0].columns[0]")
    human = runner.invoke(app, ["validate", "preflight", str(config)])
    assert CANARY not in human.output


def test_a_plan_path_with_a_config_value_is_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import PlanCompileError

    _estimate_raises(
        monkeypatch,
        PlanCompileError("orphan_fk_policy_missing", f"tables[0].{CANARY}.{CANARY}", CANARY),
    )
    config = _config(tmp_path)
    as_json = runner.invoke(app, ["validate", "preflight", str(config), "--json"])
    assert _row(as_json, "capacity.plan_uncompilable")["location"] == "tables[0]"
    human = runner.invoke(app, ["validate", "preflight", str(config)])
    assert CANARY not in human.output
