"""A failed or findings run points at its post-scan report by lookup, never by path.

Rules consulted: universal, testing, cross-cutting-concerns.

The default report is `<first target's parent>/<config stem>.post-scan.json`, so its path
carries the config operand. A failed run therefore shows `post_scan.report` as null and a
`report_location` lookup, and says `Report: written` on the terminal. Each case names the config
or the `--integrity-out` file after a marker, checks every stream, and resolves the lookup to the
exact file with its expected content. A success control keeps the path.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.integrity._fixtures import blocked_error, default_report, sha256, write_pipeline

MARKER = "f31marker"
runner = CliRunner()


def _blocked(tmp_path: Path, *flags: str, human: bool = False):
    cfg = write_pipeline(tmp_path, notes=True, name=f"{MARKER}.yaml")
    args = ["run", str(cfg), *flags] if human else ["run", str(cfg), "--json", *flags]
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        return cfg, runner.invoke(app, args)


def test_a_blocked_run_names_its_default_report_by_lookup(tmp_path: Path) -> None:
    cfg, result = _blocked(tmp_path)
    assert result.exit_code == 4, result.output
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    post = json.loads(result.stdout)["post_scan"]
    assert post["report"] is None
    assert post["report_location"] == {
        "kind": "default_report",
        "table": "customers",
        "root": "declared_target",
    }
    # Resolved from the invocation: the first target's parent and the config stem.
    report = default_report(tmp_path, cfg.name)
    assert json.loads(report.read_text(encoding="utf-8"))["config_sha256"] == sha256(
        cfg.read_bytes()
    )


def test_a_blocked_run_names_an_integrity_out_file_by_role(tmp_path: Path) -> None:
    out = tmp_path / f"{MARKER}_report.json"
    cfg, result = _blocked(tmp_path, "--integrity-out", str(out))
    assert result.exit_code == 4, result.output
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    post = json.loads(result.stdout)["post_scan"]
    assert post["report"] is None and post["report_location"] == {"kind": "integrity_out"}
    assert json.loads(out.read_text(encoding="utf-8"))["config_sha256"] == sha256(cfg.read_bytes())


def test_a_blocked_human_run_says_the_report_was_written(tmp_path: Path) -> None:
    _, result = _blocked(tmp_path, human=True)
    assert result.exit_code == 4, result.output
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    assert "Report: written" in " ".join(result.output.split())


def test_a_refused_report_write_names_the_report_by_role(tmp_path: Path) -> None:
    blocker = tmp_path / f"{MARKER}_dir"
    blocker.mkdir()
    cfg = write_pipeline(tmp_path, post={"integrity": True}, name="plain.yaml")
    result = runner.invoke(app, ["run", str(cfg), "--json", "--integrity-out", str(blocker)])
    assert result.exit_code != 0, result.output
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()


def test_a_successful_run_still_names_its_report_path(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, post={"integrity": True}, name="plain.yaml")
    result = runner.invoke(app, ["run", str(cfg), "--json"])
    assert result.exit_code == 0, result.output
    post = json.loads(result.stdout)["post_scan"]
    assert post["report"] == str(default_report(tmp_path, cfg.name).resolve())
    assert "report_location" not in post
