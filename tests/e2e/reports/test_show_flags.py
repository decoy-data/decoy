"""`decoy report show`: what `--format` and `--output` say and do."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
import typer
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app

_NO_EFFECT = "warning: --format has no effect without --output."


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder that holds the evidence of one finished run."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    (tmp_path / "in.csv").write_text("v\nalpha\n", encoding="utf-8")
    source = {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": source},
        "tables": [{"name": "t", "columns": [{"name": "v", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    result = _decoy("run", "p.yaml", "--evidence-out", "ev.json")
    assert result.exit_code == 0, result.output
    return tmp_path


def _decoy(*args: str) -> Result:
    return CliRunner().invoke(app, list(args))


def _said(result: Result) -> list[str]:
    return [line for line in result.stderr.splitlines() if line.strip()]


@pytest.mark.parametrize("fmt", ["html", "markdown"])
def test_format_without_output_is_one_warning_line(folder: Path, fmt: str) -> None:
    plain = _decoy("report", "show", "ev.json")
    named = _decoy("report", "show", "ev.json", "--format", fmt)
    assert (named.exit_code, named.stdout) == (0, plain.stdout)
    assert plain.stderr == ""
    assert _said(named) == [_NO_EFFECT]


def test_quiet_says_the_same_line_and_prints_nothing(folder: Path) -> None:
    result = _decoy("report", "show", "ev.json", "--format", "markdown", "--quiet")
    assert (result.exit_code, result.stdout) == (0, "")
    assert _said(result) == [_NO_EFFECT]


@pytest.mark.parametrize("extra", [["--json"], ["--output", "r.md"]], ids=["json", "output"])
def test_no_warning_where_json_or_a_report_is_written(folder: Path, extra: list[str]) -> None:
    result = _decoy("report", "show", "ev.json", "--format", "markdown", *extra)
    assert result.exit_code == 0 and result.stderr == "", result.output


def _option_help(name: str) -> str:
    group: Any = typer.main.get_command(app)
    show = group.commands["report"].commands["show"]
    [option] = [p for p in show.params if name in getattr(p, "opts", [])]
    return " ".join(str(option.help).split())


def test_the_show_help_says_that_output_writes_html() -> None:
    assert "HTML" in _option_help("--output")
    assert "requires --format" not in _option_help("--output")
    assert "no effect" in _option_help("--format")
