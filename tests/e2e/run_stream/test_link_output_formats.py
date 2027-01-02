"""A link whose two columns write the key in different ways is refused, naming both columns."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()
FORMAT = {"id": "date/iso8601/v1"}


def _date(name: str, *, written: bool) -> dict:
    column = {
        "name": name,
        "strategy": "passthrough",
        "logical_type": "date",
        "parse_format": FORMAT,
    }
    return {**column, "output_format": FORMAT} if written else column


def _linked(
    folder: Path, *, parent: bool, child: bool, dotted: bool = False, dot_child: bool = False
) -> Path:
    (folder / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    (folder / "p.csv").write_text("day\n2020-01-02\n2020-01-03\n", encoding="utf-8")
    seen = "seen.at" if dot_child else "seen"
    (folder / "c.csv").write_text(f"{seen},n\n2020-01-02,1\n2020-01-03,2\n", encoding="utf-8")
    top, key = ("a.b", "c") if dotted else ("p", "day")
    (folder / "a.csv").write_text("b.c\nx\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {
            top: csv_source(folder / "p.csv"),
            "c": csv_source(folder / "c.csv"),
            **({"a": csv_source(folder / "a.csv")} if dotted else {}),
        },
        "tables": [
            {"name": top, "columns": [_date(key, written=parent)]},
            *_unrelated(dotted),
            {
                "name": "c",
                "columns": [_date(seen, written=child), {"name": "n", "strategy": "passthrough"}],
            },
        ],
        "relationships": [
            {
                "parent": {"table": top, "columns": [key]},
                "children": [{"table": "c", "columns": [seen]}],
                "orphan_policy": "preserve",
                "namespace": "days",
            }
        ],
        "targets": {
            t: {"type": "file", "format": "csv", "path": str(folder / f"{t}.out.csv")}
            for t in (top, "c", *(["a"] if dotted else []))
        },
    }
    path = folder / "link.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _unrelated(dotted: bool) -> list[dict]:
    """A table `a` with a column `b.c`: its name joins to the same `a.b.c` as the parent's."""
    return (
        [{"name": "a", "columns": [{"name": "b.c", "strategy": "passthrough"}]}] if dotted else []
    )


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("parent,child", [(True, False), (False, True)])
def test_the_refusal_names_both_columns_and_the_way_out(
    tmp_path: Path, command: str, parent: bool, child: bool
) -> None:
    path = _linked(tmp_path, parent=parent, child=child)
    result = runner.invoke(app, [command, str(path)])
    said = result.stdout + result.stderr
    assert result.exit_code == 1, said
    if command == "run":  # `validate` shows the words, and the code only in its `--json`
        assert "declared_type_strategy_incompatible" in said, said
    assert "table 'c', column 'seen'" in said, said
    assert "column 'day' of table 'p'" in said, said
    assert "same output_format" in said and "neither" in said, said


@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_dotted_name_elsewhere_does_not_stand_for_the_parent(
    tmp_path: Path, command: str
) -> None:
    path = _linked(tmp_path, parent=True, child=False, dotted=True)
    result = runner.invoke(app, [command, str(path)])
    said = result.stdout + result.stderr
    assert result.exit_code == 1, said
    assert "same output_format" in said, said


@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_dot_in_the_child_column_name_keeps_the_way_out(tmp_path: Path, command: str) -> None:
    path = _linked(tmp_path, parent=True, child=False, dot_child=True)
    result = runner.invoke(app, [command, str(path)])
    said = result.stdout + result.stderr
    assert result.exit_code == 1, said
    assert "same output_format" in said and "column 'day' of table 'p'" in said, said


def test_the_way_out_works(tmp_path: Path) -> None:
    """The refusal's own advice: give both columns the same output_format."""
    path = _linked(tmp_path, parent=True, child=True)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert (tmp_path / "c.out.csv").exists()
