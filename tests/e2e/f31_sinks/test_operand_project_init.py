"""F31 PR-A commit 2: project creation and overwrite output never show the typed path.

The marker is a password-shaped file name. It is the rejected operand in each case; the
refusal names the role ("the project folder", "the output file") and nothing the user typed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT

MARKER = "password=F31MARKER"
runner = CliRunner()


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("DECOY_DEBUG", "1")
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def _clean(*results) -> None:
    for r in results:
        assert MARKER not in r.stdout + r.stderr
        assert "F31MARKER" not in r.stdout + r.stderr


@pytest.mark.parametrize("extra", [[], ["--json"], ["--quiet"]], ids=["human", "json", "quiet"])
def test_project_new_over_a_file_withholds_the_typed_name(work: Path, extra: list[str]) -> None:
    (work / MARKER).write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["project", "new", MARKER, *extra], catch_exceptions=False)
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    if "--json" in extra:
        body = json.loads(result.stdout)
        assert body["command"] == "project new" and body["status"] == "error"
        assert "the project folder" in body["error"]
    elif "--quiet" in extra:
        assert result.stdout == "" and "the project folder" in result.stderr
    else:
        assert "the project folder" in result.stderr


def test_init_declined_overwrite_withholds_the_typed_path(work: Path) -> None:
    out = work / f"{MARKER}.yaml"
    out.write_text("keep: me\n", encoding="utf-8")
    before = out.read_bytes()
    result = runner.invoke(app, ["init", "--output", out.name], input="n\n", catch_exceptions=False)
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    assert "This will overwrite the output file (" in result.stdout
    assert "aborted." in result.stdout
    assert out.read_bytes() == before


@pytest.mark.parametrize("extra", [["--json"], ["--quiet"]], ids=["json", "quiet"])
def test_init_overwrite_refusal_without_a_prompt_withholds_the_path(
    work: Path, extra: list[str]
) -> None:
    out = work / f"{MARKER}.yaml"
    out.write_text("keep: me\n", encoding="utf-8")
    result = runner.invoke(app, ["init", "--output", out.name, *extra], catch_exceptions=False)
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    assert "output file already exists" in result.stdout + result.stderr
    assert out.read_text(encoding="utf-8") == "keep: me\n"
