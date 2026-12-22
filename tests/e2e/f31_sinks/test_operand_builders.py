"""F31 PR-A commit 3: refusal builders never take the rejected operand.

Each case types a password-shaped marker where the command rejects it, reaches the branch that
used to echo it, and checks both streams in human and JSON modes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from tests.e2e.f31_sinks.test_remaining_reports import _manifest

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


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"], catch_exceptions=False), runner.invoke(
        app, argv, catch_exceptions=False
    )


def _clean(*results) -> None:
    for r in results:
        assert "F31MARKER" not in r.stdout + r.stderr, r.stdout + r.stderr


def test_malformed_scan_file_is_named_by_role(work: Path) -> None:
    bad = work / f"{MARKER}.json"
    bad.write_text("{", encoding="utf-8")
    as_json, human = _both(["scan", "fields", bad.name])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["error"] == "could not parse the scan file as JSON."
    assert "scan" not in body


def test_unknown_field_is_not_echoed_and_keeps_the_suggestion(work: Path) -> None:
    (work / "raw.csv").write_text("email,age\na@x.com,4\n", encoding="utf-8")
    made = runner.invoke(app, ["scan", "raw.csv", "--has-header", "--output", "scan.json"])
    assert made.exit_code == 0, made.output
    as_json, human = _both(["scan", "show", "scan.json", MARKER])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["suggestion"] is None


def test_missing_source_and_table_name_are_not_echoed(work: Path) -> None:
    as_json, human = _both(["scan", f"{MARKER}.csv", "--has-header"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert "does not exist" in json.loads(as_json.stdout)["error"]


def test_unknown_explain_topic_is_not_echoed(work: Path) -> None:
    as_json, human = _both(["explain", MARKER])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["error"] == "unknown topic." and "topic" not in body


def test_unknown_report_format_is_not_echoed(work: Path) -> None:
    manifest = _manifest(work / "m")
    as_json, human = _both(
        ["report", "render", str(manifest), "--format", MARKER, "--output", "r.out"]
    )
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == "unknown report format."


def test_report_show_json_with_a_bad_format_is_unaffected(work: Path) -> None:
    """On base this succeeds before the format is read; PR-A keeps that."""
    manifest = _manifest(work / "m")
    result = runner.invoke(
        app,
        ["report", "show", str(manifest), "--format", MARKER, "--output", "r.out", "--json"],
        catch_exceptions=False,
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout)["status"] == "ok"
    assert not (work / "r.out").exists()


def test_report_show_human_format_refusal_is_fixed(work: Path) -> None:
    manifest = _manifest(work / "m")
    result = runner.invoke(
        app,
        ["report", "show", str(manifest), "--format", MARKER, "--output", "r.out"],
        catch_exceptions=False,
    )
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    assert "unknown report format." in result.stderr


def test_missing_manifest_is_not_echoed_and_keeps_the_advice(work: Path) -> None:
    as_json, human = _both(["report", "show", f"{MARKER}.json"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert "does not exist" in json.loads(as_json.stdout)["error"]


def test_unsupported_init_source_extension_is_not_echoed(work: Path) -> None:
    src = work / f"{MARKER}.xlsx"
    src.write_text("x", encoding="utf-8")
    as_json, human = _both(["init", "--source", src.name, "--output", "p.yaml"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
