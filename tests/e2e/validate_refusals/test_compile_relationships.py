"""`decoy validate compile` lists each declared relationship: parent, child and columns.

Mutation: dropping the block from either renderer turns these red.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.csv_sources import csv_source
from tests.e2e.validate_refusals._project import decoy, write


def _pipeline(root: Path) -> Path:
    (root / "kids.csv").write_text("owner_ref\n1\n2\n", encoding="utf-8")

    def add_child(cfg: dict[str, Any]) -> None:
        cfg["tables"][0]["columns"][0] = {"name": "id", "strategy": "hash", "namespace": "ids"}
        cfg["sources"]["kids"] = csv_source(root / "kids.csv")
        cfg["tables"].append(
            {
                "name": "kids",
                "columns": [{"name": "owner_ref", "strategy": "hash", "namespace": "ids"}],
            }
        )
        cfg["relationships"] = [
            {
                "parent": {"table": "t1", "columns": ["id"]},
                "children": [{"table": "kids", "columns": ["owner_ref"]}],
                "orphan_policy": "preserve",
                "namespace": "ids",
            }
        ]
        cfg["targets"]["kids"] = {
            "type": "file",
            "format": "csv",
            "path": str(root / "kids.out.csv"),
        }

    return write(root, add_child)


def test_json_lists_the_relationship(tmp_path: Path) -> None:
    result = decoy("validate", "compile", _pipeline(tmp_path), "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["relationships"] == [
        {
            "parent": {"table": "t1", "columns": ["id"]},
            "children": [{"table": "kids", "columns": ["owner_ref"]}],
            "orphan_policy": "preserve",
        }
    ]


def test_the_human_output_names_it(tmp_path: Path) -> None:
    for flags in ([], ["--explain"]):
        result = decoy("validate", "compile", _pipeline(tmp_path), *flags)
        assert result.exit_code == 0, result.output
        assert "t1(id) -> kids(owner_ref)" in result.output


def test_a_config_without_relationships_has_no_block(tmp_path: Path) -> None:
    result = decoy("validate", "compile", write(tmp_path), "--json")

    assert result.exit_code == 0, result.output
    assert "relationships" not in json.loads(result.stdout)
