"""`decoy run` exits 5 for every engine capacity code and keeps the exit of the codes the engine
lists as not capacity. The set comes from the engine; the CLI keeps no copy."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_RUNTIME
from tests.csv_sources import csv_source

runner = CliRunner()


def _config(tmp_path: Path) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"code": ["AAAAA", "BBBBB"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml.dump(cfg), encoding="utf-8")
    return p


def _run(tmp_path: Path, exc: BaseException):
    cfg = _config(tmp_path)
    with mock.patch("decoy_engine.run_pipeline", side_effect=exc):
        return runner.invoke(app, ["run", str(cfg), "--json"])


def _capacity_members() -> list[str]:
    from decoy_engine.errors import CAPACITY_REASON_CODES

    return sorted(CAPACITY_REASON_CODES)


@pytest.mark.parametrize("code", _capacity_members())
def test_each_capacity_code_exits_5(tmp_path: Path, code: str) -> None:
    from decoy_engine.execution import ExecutionError

    result = _run(tmp_path, ExecutionError(code=code, message="over the memory budget."))
    assert result.exit_code == EXIT_CAPACITY
    payload = json.loads(result.output)
    assert payload["error_kind"] == "capacity"
    assert payload["code"] == code


def test_memory_error_exits_5(tmp_path: Path) -> None:
    result = _run(tmp_path, MemoryError())
    assert result.exit_code == EXIT_CAPACITY
    assert json.loads(result.output)["error_kind"] == "capacity"


@pytest.mark.parametrize(
    "code",
    [
        "storage_capacity_exhausted",
        "out_of_core_budget_invalid",
        "subset_budget_exceeded",
        "dp_budget_exceeded",
        "pool_capacity_pre_flight_unique",
    ],
)
def test_excluded_codes_keep_their_exit(tmp_path: Path, code: str) -> None:
    from decoy_engine.errors import CAPACITY_EXCLUSIONS, CAPACITY_REASON_CODES
    from decoy_engine.execution import ExecutionError

    assert code in CAPACITY_EXCLUSIONS
    assert code not in CAPACITY_REASON_CODES
    exc = ExecutionError(code=code, message="a refusal that is not capacity.")
    result = _run(tmp_path, exc)
    assert result.exit_code == EXIT_RUNTIME
    assert json.loads(result.output).get("error_kind") != "capacity"


def _cyclic_fk_config(tmp_path: Path) -> Path:
    """Two tables whose keys reference each other: no bounded route can order them."""
    n = 40
    ids = [f"k{i}" for i in range(n)]
    for name, other in (("a", "b"), ("b", "a")):
        pd.DataFrame({"id": ids, f"{other}_id": ids}).to_csv(tmp_path / f"{name}.csv", index=False)

    def table(name: str, other: str) -> dict[str, Any]:
        return {
            "name": name,
            "columns": [
                {"name": "id", "strategy": "redact"},
                {"name": f"{other}_id", "strategy": "redact"},
            ],
        }

    def link(parent: str, child: str, column: str) -> dict[str, Any]:
        return {
            "parent": {"table": parent, "columns": ["id"]},
            "children": [{"table": child, "columns": [column]}],
            "orphan_policy": "preserve",
            "namespace": f"ns_{parent}",
        }

    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {t: csv_source(tmp_path / f"{t}.csv") for t in ("a", "b")},
        "tables": [table("a", "b"), table("b", "a")],
        "relationships": [link("a", "b", "a_id"), link("b", "a", "b_id")],
        "targets": {
            t: {"type": "file", "format": "csv", "path": str(tmp_path / f"{t}.out.csv")}
            for t in ("a", "b")
        },
    }
    p = tmp_path / "cyclic.yaml"
    p.write_text(yaml.dump(cfg), encoding="utf-8")
    return p


def test_fk_oom_refusal_from_the_engine_keeps_its_exit(tmp_path: Path) -> None:
    """The engine seals `fk_full_frame_oom_risk_rejected`, so the CLI test reaches it through
    the public runner: a cyclic FK job under a budget too small to admit full-frame."""
    from decoy_engine.errors import CAPACITY_EXCLUSIONS, CAPACITY_REASON_CODES

    code = "fk_full_frame_oom_risk_rejected"
    assert code in CAPACITY_EXCLUSIONS
    assert code not in CAPACITY_REASON_CODES
    result = runner.invoke(
        app, ["run", str(_cyclic_fk_config(tmp_path)), "--max-memory", "1MB", "--json"]
    )
    assert result.exit_code == EXIT_RUNTIME, result.output
    payload = json.loads(result.output)
    assert payload["reason"]["code"] == code
    assert payload.get("error_kind") != "capacity"
