"""The `Next:` lines of `scan` repeat no file, field or table name of the user."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.scan_docs import scan_set_doc

runner = CliRunner(env={"COLUMNS": "80"})


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _scan_file(name: str, field: str) -> str:
    fields = [{"name": field, "pii_score": 0.9, "detector_hits": ["email"]}]
    Path(name).write_text(json.dumps(scan_set_doc(fields, table="t")), encoding="utf-8")
    return name


def _next(args: list[str]) -> str:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    (line,) = [line for line in result.output.splitlines() if line.startswith("Next:")]
    return line


def test_scan_fields_and_show_name_no_file_or_field() -> None:
    _scan_file("my scan.json", "e mail")
    for args in (["scan", "fields", "my scan.json"], ["scan", "show", "my scan.json", "e mail"]):
        line = _next(args)
        assert "my scan" not in line and "e mail" not in line, line
        assert "decoy scan " in line


def test_scan_diff_names_no_file_or_field() -> None:
    Path("old.json").write_text(json.dumps(scan_set_doc([], table="t")), encoding="utf-8")
    _scan_file("my new.json", "e mail")
    line = _next(["scan", "diff", "old.json", "my new.json"])
    assert "my new" not in line and "e mail" not in line, line
    assert "decoy scan show" in line


def test_scan_of_a_file_names_neither_it_nor_the_saved_path() -> None:
    Path("my people.csv").write_text("note\nalpha\nbeta\n", encoding="utf-8")
    for extra in ([], ["-o", "my people.json"]):
        line = _next(["scan", "my people.csv", "--has-header", *extra])
        assert "my people" not in line, line
        assert "decoy scan fields" in line
