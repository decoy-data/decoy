"""`--help` keeps one option and one example per line."""

from __future__ import annotations

import subprocess
import sys

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner(env={"COLUMNS": "120"})


def _lines(*command: str) -> list[str]:
    result = runner.invoke(app, [*command, "--help"])
    assert result.exit_code == 0, result.output
    return [line.strip() for line in result.output.splitlines()]


@pytest.mark.parametrize(
    ("command", "starts"),
    [
        (("scan",), ["--has-header / --no-header", "--column-names TEXT", "--layout PATH"]),
        (("validate",), ["--fail-on-warning", "--json", "-q, --quiet"]),
        (("scan", "diff"), ["decoy scan diff baseline.json new.json", "decoy scan diff --latest"]),
    ],
)
def test_each_option_and_example_starts_its_own_line(
    command: tuple[str, ...], starts: list[str]
) -> None:
    lines = _lines(*command)
    for start in starts:
        assert any(line.startswith(start) for line in lines), (start, lines)


def test_prose_still_flows() -> None:
    assert any(line.startswith("Generate synthetic data: decoy fit") for line in _lines())


def test_narrow_help_still_starts_each_option_on_a_line() -> None:
    result = CliRunner(env={"COLUMNS": "40"}).invoke(app, ["scan", "--help"])
    lines = [line.strip() for line in result.output.splitlines()]
    for start in ("--has-header", "--column-names", "--layout"):
        assert any(line.startswith(start) for line in lines), (start, lines)


def test_colourless_help_holds_no_escape_code() -> None:
    result = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"}).invoke(
        app, ["scan", "--help"], color=False
    )
    assert "\x1b" not in result.output and "--has-header / --no-header" in result.output


# A second Typer program, in its own interpreter so no earlier import has touched Typer.
_OTHER_PROGRAM = """
import typer
from typer.testing import CliRunner

other = typer.Typer()


@other.command(epilog="Examples:\\n  one\\n  two\\n\\n[bold]three[/bold]")
def run() -> None:
    "Do it."


def show():
    return CliRunner(env={"COLUMNS": "80"}).invoke(other, ["--help"]).output


before = show()
import decoy.api
import decoy.__main__

assert show() == before, show()
"""


def test_importing_decoy_leaves_another_programs_help_alone() -> None:
    done = subprocess.run(
        [sys.executable, "-c", _OTHER_PROGRAM], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
