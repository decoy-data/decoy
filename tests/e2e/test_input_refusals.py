"""Round-2 regressions: a file the command line names that is not usable exits 1, one JSON object.

The general rule is pinned by `tests/sentry/cli_text/test_parameter_exit_matrix.py`; these are the
specific commands Codex found exiting 2, printing a URL credential or printing nothing under
`--json`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


def test_scan_of_a_missing_file_exits_input(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(tmp_path / "missing.csv"), "--has-header"])
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


def test_report_show_of_a_folder_exits_input(tmp_path: Path) -> None:
    result = runner.invoke(app, ["report", "show", str(tmp_path)])
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a non-root POSIX user")
def test_fit_of_an_unreadable_file_exits_input(tmp_path: Path) -> None:
    locked = tmp_path / "locked.csv"
    locked.write_text("a\n1\n", encoding="utf-8")
    locked.chmod(0)
    try:
        result = runner.invoke(app, ["fit", str(locked)])
    finally:
        locked.chmod(0o600)
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


def test_a_url_credential_is_not_echoed(tmp_path: Path) -> None:
    url = "https://user:MARKER_SECRET_9@example.invalid/p.yaml"
    for argv in (["fit", url], ["run", url]):
        result = runner.invoke(app, argv)
        assert result.exit_code == 1, result.output
        assert "MARKER_SECRET_9" not in result.output


def test_fit_of_a_missing_file_under_json_prints_one_error_object(tmp_path: Path) -> None:
    result = runner.invoke(app, ["fit", str(tmp_path / "missing.csv"), "--json"])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert (doc["command"], doc["status"], doc["code"]) == ("fit", "error", "layout.input_missing")


def test_an_empty_key_label_with_a_valid_env_key_is_a_usage_error(tmp_path: Path) -> None:
    cfg = tmp_path / "p.yaml"
    cfg.write_text("version: 2\nsources: {}\ntables: []\ntargets: {}\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["run", str(cfg), "--key-label", "", "--json"],
        env={"DECOY_MASTER_KEY": "ab" * 32},
    )
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)["result"]["exit_code"] == 2
