"""Helpers for the operand-echo fixtures: a marker no refusal may print, and clean-room env."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

# Shaped like a token. A refusal that echoes any operand shows it.
MARK = "ghp_ZQXMARK7731"
runner = CliRunner()


@pytest.fixture(autouse=True)
def clean_room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home and folder, and none of the `DECOY_*` values a developer box may hold."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("DECOY_HOME", str(home / ".decoy"))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def invoke(args: list[str], env: dict[str, str] | None = None):
    return runner.invoke(app, args, env=env)


def assert_no_echo(result) -> None:
    assert MARK not in result.stdout, result.stdout
    assert MARK not in result.stderr, result.stderr


def one_document(result) -> dict:
    """All of stdout as one JSON object (`json.loads` fails on a second document)."""
    document = json.loads(result.stdout)
    assert isinstance(document, dict)
    return document


def assert_usage_document(result) -> dict:
    document = one_document(result)
    assert result.exit_code == 2, result.output
    assert (document["status"], document["code"]) == ("error", "cli.usage"), document
    assert result.stderr == ""
    assert_no_echo(result)
    return document


def assert_usage_line(result, *, mentions: str | None = None) -> str:
    assert result.exit_code == 2, result.output
    assert result.stdout == ""
    assert "[cli.usage]" in result.stderr, result.stderr
    assert "Traceback" not in result.stderr and "internal error" not in result.stderr
    assert_no_echo(result)
    if mentions is not None:
        assert mentions in result.stderr, result.stderr
    return result.stderr
