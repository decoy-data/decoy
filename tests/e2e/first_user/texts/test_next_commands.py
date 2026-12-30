"""The `Next:` lines of `scan` say what to run and repeat nothing the user typed."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app

# 80 columns: the line must still come out whole.
runner = CliRunner(env={"COLUMNS": "80"})

# The user's own words. None of them may come back in a `Next:` line.
FOLDER = "data folder"
SOURCE = f"{FOLDER}/people.csv"


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    Path(FOLDER).mkdir()
    Path(SOURCE).write_text("id,email\n1,a@example.invalid\n", encoding="utf-8")
    Path(f"{FOLDER}/other.csv").write_text("code\nx\ny\n", encoding="utf-8")


def _run(args: list[str]) -> Result:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    return result


def _next_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("Next:")]


def _assert_no_operand(lines: list[str], *words: str) -> None:
    for line in lines:
        for word in words:
            assert word not in line, line


def test_the_fixed_part_of_the_scan_line_runs() -> None:
    args = ["scan", SOURCE, "--has-header", "--rows", "0"]
    (line,) = _next_lines(_run(args).output)
    assert line == (
        "Next: run the same command again with --output scan.json, then: "
        "decoy scan fields scan.json"
    )
    _run([*args, "--output", "scan.json"])
    _run(shlex.split(line.split("then: decoy ", 1)[1]))


@pytest.mark.parametrize("files", [[SOURCE], [SOURCE, f"{FOLDER}/other.csv"]])
def test_after_a_save_the_line_names_no_file_or_table(files: list[str]) -> None:
    scan = ["scan", *files, "--has-header", "--output", "my scan.json"]
    lines = _next_lines(_run(scan).output)
    table = ["--table", "people"] if len(files) > 1 else []
    lines += _next_lines(_run(["scan", "fields", "my scan.json", *table]).output)
    lines += _next_lines(_run(["scan", "show", "my scan.json", "email", *table]).output)
    Path(SOURCE).write_text("id,email\n1,x\n", encoding="utf-8")
    _run(["scan", *files, "--has-header", "--output", "older.json"])
    Path(SOURCE).write_text("id,email\n1,a@example.invalid\n", encoding="utf-8")
    lines += _next_lines(_run(["scan", "diff", "older.json", "my scan.json", *table]).output)
    assert len(lines) == 4, lines
    assert ("--table NAME" in lines[0]) is (len(files) > 1)
    _assert_no_operand(lines, FOLDER, "my scan", "older", "people", "email")


def test_the_line_after_save_names_no_library_or_table() -> None:
    args = ["scan", SOURCE, "--no-header", "--column-names", "first,second", "--save"]
    lines = _next_lines(_run([*args, "--library", "my lib"]).output)
    assert any("decoy scan diff --latest" in line for line in lines), lines
    _assert_no_operand(lines, FOLDER, "my lib", "first", "second", "people")


def test_save_and_diff_use_the_library_of_the_named_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(["project", "new", "proj"])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    Path("t.csv").write_text("1\n2\n", encoding="utf-8")
    project = ["--project", str(tmp_path / "proj")]
    args = [*project, "scan", "t.csv", "--no-header", "--column-names", "a", "--save"]
    _run(args)
    _run(args)
    assert list((tmp_path / "proj" / ".decoy").rglob("*"))
    _run([*project, "scan", "diff", "--latest"])


@pytest.mark.parametrize("extra", [[], ["--table", "nope"]])
@pytest.mark.parametrize("command", [["fields"], ["show", "a"], ["diff", "none.json"]])
def test_a_saved_scan_with_no_table_is_refused(command: list[str], extra: list[str]) -> None:
    _run(["scan", SOURCE, "--has-header", "--output", "one.json"])
    doc = json.loads(Path("one.json").read_text(encoding="utf-8"))
    doc["tables"] = []
    Path("none.json").write_text(json.dumps(doc), encoding="utf-8")
    result = runner.invoke(app, ["scan", command[0], "none.json", *command[1:], *extra])
    assert result.exit_code == 1, result.output
    assert "the scan holds no table" in result.stderr, result.stderr
