"""A rejected operand never reaches stdout, stderr or any `--json` member.

`init --preset` and `scan show FIELD` used to copy the operand into the error context and print
it through the name rule. Each case plants a credential URL and a bare-word token that passes
the name rule, in both output modes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

PASSWORD = "F31PASSWORD"
BARE = "F31BAREWORDTOKEN"
OPERANDS = [f"https://u:{PASSWORD}@example.invalid/x", BARE]
runner = CliRunner()


def _no_marker(*results) -> None:
    for r in results:
        text = r.stdout + r.stderr
        assert PASSWORD not in text, text
        assert BARE not in text, text


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "people.csv").write_text(
        "id,email\n" + "".join(f"{i},u{i}@example.com\n" for i in range(30)), encoding="utf-8"
    )
    return tmp_path


@pytest.mark.parametrize("operand", OPERANDS)
def test_init_unknown_preset_shows_no_operand(work: Path, operand: str) -> None:
    as_json = runner.invoke(app, ["init", "--preset", operand, "-o", "o.yaml", "--json"])
    human = runner.invoke(app, ["init", "--preset", operand, "-o", "o.yaml"])
    assert as_json.exit_code == human.exit_code == 1
    _no_marker(as_json, human)
    assert "unknown preset." in human.stderr
    payload = json.loads(as_json.stdout)
    assert payload["error"] == "unknown preset."
    assert "preset" not in payload


@pytest.mark.parametrize("operand", OPERANDS)
def test_scan_show_unknown_field_shows_no_operand(work: Path, operand: str) -> None:
    runner.invoke(app, ["scan", "people.csv", "--has-header", "--output", "scan.json"])
    as_json = runner.invoke(app, ["scan", "show", "scan.json", operand, "--json"])
    human = runner.invoke(app, ["scan", "show", "scan.json", operand])
    assert as_json.exit_code == human.exit_code == 1
    _no_marker(as_json, human)
    assert "Field not in scan." in human.stderr
    payload = json.loads(as_json.stdout)
    assert payload["error"] == "Field not in scan."
    assert "field" not in payload


LOCATORS = [f"host=db.internal user=ci password={PASSWORD}", BARE]


@pytest.mark.parametrize("operand", LOCATORS)
@pytest.mark.parametrize("sub", [["show", "{o}", "email"], ["fields", "{o}"]])
def test_scan_missing_locator_shows_no_operand(work: Path, operand: str, sub: list[str]) -> None:
    argv = ["scan", *[a.replace("{o}", operand) for a in sub]]
    as_json = runner.invoke(app, [*argv, "--json"])
    human = runner.invoke(app, argv)
    assert as_json.exit_code == human.exit_code == 1
    _no_marker(as_json, human)
    assert "file not found" in human.stderr
    assert "scan" not in json.loads(as_json.stdout)


@pytest.mark.parametrize("operand", [BARE, f"x y {PASSWORD}"])
def test_scan_show_unknown_table_shows_no_operand(work: Path, operand: str) -> None:
    runner.invoke(app, ["scan", "people.csv", "--has-header", "--output", "scan.json"])
    as_json = runner.invoke(
        app, ["scan", "show", "scan.json", "email", "--table", operand, "--json"]
    )
    human = runner.invoke(app, ["scan", "show", "scan.json", "email", "--table", operand])
    assert as_json.exit_code == human.exit_code == 1
    _no_marker(as_json, human)
    assert "has no such table; it holds: people" in human.stderr
