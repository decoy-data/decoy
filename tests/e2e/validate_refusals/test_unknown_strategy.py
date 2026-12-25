"""An unknown strategy name is refused at validate and compile, not only at run.

The known names are the engine's public `strategy_catalog()` plus `from_parent`. An FK child
column takes its value from the parent, so the run never looks its name up and neither does
this check. The message names the table and column by location and never echoes the name.

Mutation: dropping the check turns the refusal tests red; checking FK child columns too turns
the relationship test red.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.csv_sources import csv_source
from tests.e2e.validate_refusals._project import decoy, write
from tests.keyed_secret import mask_secret  # noqa: F401  (fixture)

CODE = "mask.unknown_strategy"


def _unknown(cfg: dict[str, Any]) -> None:
    cfg["tables"][0]["columns"][1]["strategy"] = "no_such_canary"


def test_validate_refuses_and_names_the_column(tmp_path: Path) -> None:
    cfg = write(tmp_path, _unknown)

    result = decoy("validate", cfg, "--json")

    assert result.exit_code == 1, result.output
    (message,) = [m for m in json.loads(result.stdout)["messages"] if m["code"] == CODE]
    assert "t1" in message["location"] and "note" in message["location"]
    assert "no_such_canary" not in result.output


def test_validate_compile_refuses(tmp_path: Path) -> None:
    cfg = write(tmp_path, _unknown)

    result = decoy("validate", "compile", cfg, "--json")

    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == CODE
    assert "no_such_canary" not in result.output


def test_run_agrees_and_writes_nothing(tmp_path: Path) -> None:
    cfg = write(tmp_path, _unknown)

    result = decoy("run", cfg, "--no-native")

    assert result.exit_code == 1, result.output
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.usefixtures("mask_secret")
def test_an_fk_child_column_is_not_looked_up(tmp_path: Path) -> None:
    (tmp_path / "child.csv").write_text("parent_id\n1\n2\n", encoding="utf-8")

    def add_child(cfg: dict[str, Any]) -> None:
        cfg["sources"]["child"] = csv_source(tmp_path / "child.csv")
        cfg["tables"].append(
            {"name": "child", "columns": [{"name": "parent_id", "strategy": "inherited_name"}]}
        )
        cfg["relationships"] = [
            {
                "parent": {"table": "t1", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ids",
            }
        ]
        cfg["targets"]["child"] = {
            "type": "file",
            "format": "csv",
            "path": str(tmp_path / "child.out.csv"),
        }

    def keyed(cfg: dict[str, Any]) -> None:
        add_child(cfg)
        cfg["global_settings"]["mask_secret_ref"] = "env:DECOY_TEST_MASK_SECRET"

    cfg = write(tmp_path, keyed)

    for command in (["validate"], ["validate", "compile"], ["run", "--no-native"]):
        result = decoy(*command, cfg)
        assert result.exit_code == 0, result.output
