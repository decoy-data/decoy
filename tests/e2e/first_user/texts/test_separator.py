"""`scan` and `init` warn when a CSV looks separated by another character."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner(env={"COLUMNS": "300"})


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))


@pytest.mark.parametrize(
    ("sep", "setting"),
    [(";", 'delimiter: ";"'), ("\t", ".tsv"), ("|", 'delimiter: "|"')],
)
@pytest.mark.parametrize("command", ["scan", "init"])
def test_one_column_holding_a_separator_warns_once(command: str, sep: str, setting: str) -> None:
    Path("s.csv").write_text(f"id{sep}note\n1{sep}hello\n", encoding="utf-8")
    args = [command, "s.csv", "--has-header"]
    if command == "init":
        args += ["--output", "p.yaml"]
    result = runner.invoke(app, args)
    # `init` already refuses a column name with a tab in it; the warning still comes first.
    assert result.exit_code == (1 if (command, sep) == ("init", "\t") else 0), result.output
    assert result.stderr.count("may be separated by") == 1, result.stderr
    assert setting in result.stderr


@pytest.mark.parametrize(
    ("text", "seen"),
    [("id,note\n1,a\n", "a comma"), ("id;note\n1;a\n", "';'")],
)
def test_a_tsv_warns_about_the_separator_it_does_not_use(text: str, seen: str) -> None:
    Path("t.tsv").write_text(text, encoding="utf-8")
    result = runner.invoke(app, ["scan", "t.tsv", "--has-header"])
    assert result.exit_code == 0, result.output
    assert f"holds {seen}" in result.stderr and "not by tabs" in result.stderr


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("one.csv", "note\na;b\n"),
        ("two.csv", "a;x,b\n1,2\n"),
        ("t.tsv", "a\tb\n1\t2\n"),
    ],
)
def test_an_ordinary_file_does_not_warn(name: str, text: str) -> None:
    Path(name).write_text(text, encoding="utf-8")
    result = runner.invoke(app, ["scan", name, "--has-header"])
    assert result.exit_code == 0, result.output
    assert "separated" not in result.stderr


def test_a_name_the_user_typed_is_not_judged() -> None:
    Path("n.csv").write_text("1\n2\n", encoding="utf-8")
    args = ["scan", "n.csv", "--no-header", "--column-names", "gross|net"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "separated" not in result.stderr
