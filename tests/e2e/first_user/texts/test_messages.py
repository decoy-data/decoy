"""Messages a first user reads: fixed words stay visible, and a refusal names the way out."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner(env={"COLUMNS": "200"})


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))


@pytest.mark.parametrize(("old", "new"), [("old.json", "new.json"), ("latest", "x.json")])
def test_a_flag_rule_names_its_own_words(old: str, new: str) -> None:
    result = runner.invoke(app, ["scan", "diff", "--latest", old, new])
    assert result.exit_code == 2
    assert "--latest and old are mutually exclusive." in result.stderr


def test_a_model_that_cannot_run_names_its_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("decoy_engine.detection.ner.spacy_installed", lambda: False)
    Path("a.csv").write_text("a\n1\n", encoding="utf-8")
    result = runner.invoke(app, ["scan", "a.csv", "--has-header", "--detectors", "ner"])
    assert result.exit_code == 1, result.output
    assert "the ner model en_core_web_sm cannot run here." in result.stderr


def test_a_missing_file_is_still_not_echoed() -> None:
    result = runner.invoke(app, ["scan", "hunter2", "--has-header"])
    assert result.exit_code == 1
    assert "hunter2" not in result.output


@pytest.mark.parametrize(
    "command",
    [["fields"], ["show", "a"], ["diff", "s.json"]],
)
def test_a_saved_scan_of_two_tables_hints_the_table_flag(command: list[str]) -> None:
    Path("one.csv").write_text("a\n1\n", encoding="utf-8")
    Path("two.csv").write_text("b\n1\n", encoding="utf-8")
    made = runner.invoke(app, ["scan", "one.csv", "two.csv", "--has-header", "-o", "s.json"])
    assert made.exit_code == 0, made.output
    argv = ["scan", command[0], "s.json", *command[1:]]
    for extra in ([], ["--table", "nope"]):
        result = runner.invoke(app, [*argv, *extra, "--json"])
        assert result.exit_code == 1
        assert json.loads(result.stdout)["hint"] == "add --table NAME"


@pytest.mark.parametrize("flag", ["--has-header", "--no-header"])
def test_fit_says_it_takes_no_header_flag(flag: str) -> None:
    Path("a.csv").write_text("a\n1\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "a.csv", flag, "-o", "f.json"])
    assert result.exit_code == 2
    assert "row 1 of the source is always read as the column names" in result.stderr
    assert not Path("f.json").exists()


def test_fit_keeps_its_usual_text_for_any_other_unknown_flag() -> None:
    Path("a.csv").write_text("a\n1\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "a.csv", "--frobnicate"])
    assert result.exit_code == 2
    assert "No such option" in result.stderr and "header" not in result.stderr
