"""A report is named only after its write, and a refused write is named by its role.

Rules consulted: universal, testing, cross-cutting-concerns.

Each case names an operand after a marker, checks stdout and stderr (stderr under `--json` too),
and resolves any lookup to the exact file with its expected content.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.integrity._fixtures import blocked_error, sha256, write_pipeline

MARKER = "f31marker"
runner = CliRunner()


def _blocked(cfg: Path, *flags: str):
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        return runner.invoke(app, ["run", str(cfg), "--json", *flags])


def test_a_refused_report_write_warns_by_role_and_publishes_no_reference(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, notes=True, name=f"{MARKER}.yaml")
    in_the_way = tmp_path / f"{MARKER}_file"
    in_the_way.write_text("not a folder\n", encoding="utf-8")
    result = _blocked(cfg, "--integrity-out", str(in_the_way / "report.json"))
    assert result.exit_code == 4, result.output
    post = json.loads(result.stdout)["post_scan"]
    assert post["report"] is None and "report_location" not in post
    warning = [line for line in result.stderr.splitlines() if "integrity_write_failed" in line]
    assert len(warning) == 1 and "(integrity_out)" in warning[0], result.stderr
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    assert in_the_way.read_text(encoding="utf-8") == "not a folder\n"


def test_a_default_report_under_a_nested_braced_target_is_found_beside_it(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, notes=True, name="case.v1.yaml")
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    data["targets"]["customers"]["path"] = "nested/{orders}/rows.csv"
    data["targets"]["orders"]["path"] = "nested/{orders}/other.csv"
    cfg.write_text(yaml.dump(data), encoding="utf-8")
    out = tmp_path / f"{MARKER}_out"
    result = _blocked(cfg, "--out-dir", str(out))
    assert result.exit_code == 4, result.output
    post = json.loads(result.stdout)["post_scan"]
    assert post["report"] is None
    assert post["report_location"] == {
        "kind": "default_report",
        "table": "customers",
        "root": "out_dir",
    }
    # Resolved from the invocation: the out dir, the first target's nested parent, the config stem.
    report = out / "nested" / "{orders}" / "case.v1.post-scan.json"
    assert json.loads(report.read_text(encoding="utf-8"))["config_sha256"] == sha256(
        cfg.read_bytes()
    )
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
