"""`--help` keeps one option and one example per line."""

from __future__ import annotations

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
