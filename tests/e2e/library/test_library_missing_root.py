"""A `--library` that is not an existing folder is a refusal, not an empty, clean library."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
RECORD = "sha256:" + "0" * 64
COMMANDS = [
    ["fsck"],
    ["list"],
    ["show", RECORD],
    ["diff", RECORD, RECORD],
    ["ref", "sample-run/main"],
    ["export", "-o", "exported.json"],
    ["prune", "--older-than", "30d"],
    ["clean"],
]


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)


@pytest.mark.parametrize("command", COMMANDS, ids=[c[0] for c in COMMANDS])
@pytest.mark.parametrize(
    ("shape", "code"), [("missing", "layout.input_missing"), ("file", "layout.input_wrong_kind")]
)
def test_a_library_that_is_not_a_folder_exits_1(
    tmp_path: Path, command: list[str], shape: str, code: str
) -> None:
    target = tmp_path / "lib"
    if shape == "file":
        target.write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["library", *command, "--library", str(target)])
    assert result.exit_code == 1, (result.output, result.exception)
    assert code in result.output
    assert target.exists() == (shape == "file")


def test_library_path_refuses_a_file(tmp_path: Path) -> None:
    (tmp_path / "lib").write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["library", "path", "--library", str(tmp_path / "lib")])
    assert result.exit_code == 1, result.output


def test_library_path_still_answers_for_a_folder_not_made_yet(tmp_path: Path) -> None:
    result = runner.invoke(app, ["library", "path", "--library", str(tmp_path / "later")])
    assert result.exit_code == 0, result.output


def test_an_existing_empty_folder_is_a_clean_library(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    result = runner.invoke(app, ["library", "fsck", "--library", str(tmp_path / "empty")])
    assert result.exit_code == 0, result.output
