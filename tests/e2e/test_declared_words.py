"""A word such as `NA` in a column with a declared type is the text it is; an empty field is empty."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

INTEGER = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
WORDS = ["NA", '"NA"', "N/A", "n/a", "null", "NULL", "None", "nan"]


def _run(folder: Path, cell: str, column: dict[str, Any]) -> tuple[int, str, list[str]]:
    """The exit code, the output and the cells of `v` that a run leaves."""
    (folder / "in.csv").write_text(f"id,v\n1,40\n2,{cell}\n", "utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "csv", "path": "in.csv", "has_header": True}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "v", "strategy": "passthrough", **column},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), "utf-8")
    result = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    written = list(folder.rglob("t.csv"))
    if not written:
        return result.exit_code, result.output, []
    with written[0].open(encoding="utf-8", newline="") as handle:
        return result.exit_code, result.output, [row["v"] for row in csv.DictReader(handle)]


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("word", WORDS)
def test_a_word_in_a_number_column_stops_the_run(word: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, word, INTEGER)
    assert code != 0 and cells == []
    assert "declared_integer_invalid" in said


@pytest.mark.parametrize("word", WORDS)
def test_a_word_in_a_text_column_stays(word: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, word, TEXT)
    assert code == 0, said
    assert cells == ["40", word.strip('"')]


@pytest.mark.parametrize("cell", ["", '""'])
@pytest.mark.parametrize("policy", ["fail", "null"])
def test_an_empty_field_is_empty(cell: str, policy: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, cell, {**INTEGER, "error_policy": policy})
    assert code == 0, said
    assert cells == ["40", ""]


def test_a_listed_word_is_empty(tmp_path: Path) -> None:
    listed = {**INTEGER, "sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}}
    code, said, cells = _run(tmp_path, "NA", listed)
    assert code == 0, said
    assert cells == ["40", ""]


def test_a_word_that_is_not_listed_stops_the_run(tmp_path: Path) -> None:
    listed = {**INTEGER, "sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}}
    code, _said, cells = _run(tmp_path, "n/a", listed)
    assert code != 0 and cells == []


def test_a_word_in_a_column_with_no_type_is_empty(tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, "NA", {})
    assert code == 0, said
    assert cells == ["40", ""]
