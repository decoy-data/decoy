"""The `Next:` line of `scan` prints a command that runs exactly as printed."""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

# 80 columns: a command split over two lines, or boxed, would not run when copied.
runner = CliRunner(env={"COLUMNS": "80"})


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    data = Path("data folder")
    data.mkdir()
    (data / "raw.csv").write_text("a1,b1\na2,b2\n", encoding="utf-8")
    (data / "t.csv").write_text("id,email\n1,a@example.invalid\n", encoding="utf-8")
    (data / "u.csv").write_text("code\nx\ny\n", encoding="utf-8")
    (data / "odd.data").write_text("id\n1\n2\n", encoding="utf-8")
    (data / "rec.fwf").write_text("qa1001 alpha\n", encoding="utf-8")
    (data / "layout.yaml").write_text(
        "columns:\n  - {name: id, start: 0, width: 6}\n  - {name: word, start: 7, width: 5}\n",
        encoding="utf-8",
    )


def _run(args: list[str]) -> str:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    return result.output


def _printed(output: str, holding: str = "decoy") -> list[str]:
    """The arguments of the one printed command, taken from its own whole line."""
    (line,) = [x for x in output.splitlines() if x.startswith("Next:") and holding in x]
    command = line[line.index("decoy ") :]
    return shlex.split(command)[1:]


@pytest.mark.parametrize(
    "args",
    [
        ["data folder/t.csv", "--has-header"],
        ["data folder/raw.csv", "--no-header", "--column-names", "first name,b"],
        ["data folder/rec.fwf", "--layout", "data folder/layout.yaml"],
        ["data folder/odd.data", "--format", "delimited", "--has-header"],
    ],
)
def test_scan_prints_a_command_that_runs(args: list[str]) -> None:
    command = _printed(_run(["scan", *args]))
    assert command[0] == "scan"
    assert Path("scan.json").exists() is False
    _run(command)
    assert Path("scan.json").exists()


def test_fields_show_and_diff_of_one_table_keep_the_table() -> None:
    both = ["data folder/t.csv", "data folder/u.csv", "--has-header"]
    fields = _printed(_run(["scan", *both, "--output", "two.json"]))
    show = _printed(_run(fields))
    assert show[:2] == ["scan", "show"]
    _run(_printed(_run(show)))
    _run(["scan", "data folder/u.csv", "--has-header", "--output", "before.json"])
    Path("data folder/u.csv").write_text("code\na@example.invalid\n", encoding="utf-8")
    _run(["scan", *both, "--output", "after.json"])
    _run(["scan", "data folder/t.csv", "data folder/u.csv", "--has-header", "-o", "old.json"])
    Path("data folder/u.csv").write_text("code\nx\n", encoding="utf-8")
    _run(["scan", *both, "--output", "old.json"])
    _run(_printed(_run(["scan", "diff", "old.json", "after.json", "--table", "u"])))


def test_save_to_another_library_names_it_in_the_diff_command() -> None:
    args = ["scan", "data folder/t.csv", "--no-header", "--column-names", "a,b", "--save"]
    args += ["--library", "my lib"]
    _run(args)
    command = _printed(_run(args), "diff --latest")
    assert command[:3] == ["scan", "diff", "--latest"]
    _run(command)
