"""An unknown strategy name is refused at validate and compile, not only at run.

The known names are the engine's public `strategy_catalog()`. An FK child column is judged by the
rule of its parent key, and a composite column is drawn by its provider, so the run never looks those
names up and neither does this check. The message names the table and column by location and never echoes the name.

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
def test_an_fk_child_column_is_judged_by_its_parent_key(tmp_path: Path) -> None:
    (tmp_path / "child.csv").write_text("parent_id\n1\n2\n", encoding="utf-8")

    def add_child(cfg: dict[str, Any]) -> None:
        # A masked parent key: the engine refuses a child rule below an unmasked one.
        cfg["tables"][0]["columns"][0] = {"name": "id", "strategy": "hash", "namespace": "ids"}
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

    result = decoy("validate", cfg, "--json")

    assert result.exit_code == 1, result.output
    codes = [m["code"] for m in json.loads(result.stdout)["messages"]]
    assert "relationship_child_rule_differs" in codes and CODE not in codes
    assert "inherited_name" not in result.output


def test_from_parent_without_a_relationship_is_refused(tmp_path: Path) -> None:
    def orphan(cfg: dict[str, Any]) -> None:
        cfg["tables"][0]["columns"][1]["strategy"] = "from_parent"

    result = decoy("validate", write(tmp_path, orphan), "--json")

    assert result.exit_code == 1, result.output
    assert CODE in [m["code"] for m in json.loads(result.stdout)["messages"]]


@pytest.mark.usefixtures("mask_secret")
def test_a_coherent_group_member_is_not_looked_up(tmp_path: Path) -> None:
    (tmp_path / "who.csv").write_text(
        "first_name,last_name,email\nAda,Low,a@example.invalid\n", encoding="utf-8"
    )

    def group(cfg: dict[str, Any]) -> None:
        cfg["global_settings"]["mask_secret_ref"] = "env:DECOY_TEST_MASK_SECRET"
        cfg["sources"]["t1"] = csv_source(tmp_path / "who.csv")
        names = ["first_name", "last_name", "email"]
        cfg["tables"][0]["columns"] = [
            {
                "name": name,
                "strategy": "inherited_name" if name == "last_name" else "faker",
                "provider": "composite_name_email",
                "namespace": "who",
                "deterministic": True,
                "coherent_with": [other for other in names if other != name],
            }
            for name in names
        ]

    cfg = write(tmp_path, group)

    for command in (["validate"], ["run", "--no-native"]):
        result = decoy(*command, cfg)
        assert result.exit_code == 0, result.output


@pytest.mark.usefixtures("mask_secret")
def test_a_lone_composite_column_is_not_looked_up(tmp_path: Path) -> None:
    (tmp_path / "who.csv").write_text(
        "first_name,last_name,email\nAda,Low,a@example.invalid\n", encoding="utf-8"
    )

    def lone(cfg: dict[str, Any]) -> None:
        cfg["global_settings"]["mask_secret_ref"] = "env:DECOY_TEST_MASK_SECRET"
        cfg["sources"]["t1"] = csv_source(tmp_path / "who.csv")
        cfg["tables"][0]["columns"] = [
            {
                "name": "first_name",
                "strategy": "from_parent",
                "provider": "composite_name_email",
                "namespace": "who",
                "deterministic": True,
            },
            {"name": "last_name", "strategy": "passthrough"},
            {"name": "email", "strategy": "passthrough"},
        ]

    cfg = write(tmp_path, lone)

    result = decoy("validate", cfg)

    assert result.exit_code == 0, result.output
