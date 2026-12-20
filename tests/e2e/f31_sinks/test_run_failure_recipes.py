"""Each lookup recipe a failed run can emit resolves to its exact file, from the invocation.

Rules consulted: universal, testing, cross-cutting-concerns.

Covers the explicit `--integrity-out` override on the strict route, and the
strict side report that shows its exact path (a declared name under the working folder). Each
case names its operands after a marker, checks both streams, and reads the resolved file back.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.delivery_sink._support import project
from tests.e2e.integrity._fixtures import blocked_error
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

MARKER = "f31marker"
runner = CliRunner()
posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)


@posix
def test_an_explicit_report_override_wins_on_the_strict_route(tmp_path: Path) -> None:
    from tests.e2e.delivery_sink.test_sink_round2 import _blocked

    out = tmp_path / f"{MARKER}_report.json"
    root, result = _blocked(tmp_path, "--integrity-out", str(out))
    assert result.exit_code == 4, result.output[-500:]
    body = json.loads(result.output[result.output.index("{") :])
    assert MARKER not in result.stdout.lower() and MARKER not in result.stderr.lower()
    assert body["post_scan"]["report"] is None
    assert body["post_scan"]["report_location"] == {"kind": "integrity_out"}
    assert "config_sha256" in json.loads(out.read_text(encoding="utf-8"))
    # The override replaces the side report, which is not written beside the run folder.
    assert not list((root / "out" / "orders").glob("*.post-scan.json"))


@posix
def test_a_strict_report_under_a_declared_name_in_the_working_folder_shows_its_path(
    tmp_path: Path, monkeypatch
) -> None:
    root, yml = project(tmp_path, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["name"] = "sales_demo"
    cfg["post_scan"] = {"integrity": True}
    local = root / f"{MARKER}.yaml"
    local.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.chdir(root)
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        result = runner.invoke(app, ["run", local.name, "--json"])
    assert result.exit_code == 4, result.output[-500:]
    body = json.loads(result.output[result.output.index("{") :])
    assert MARKER not in result.stdout.lower() and MARKER not in result.stderr.lower()
    (report,) = (root / "out" / "sales_demo").glob("*.post-scan.json")
    # Every part is the run's own (the working folder, the declared name, the allocated id).
    assert body["post_scan"]["report"] == str(report.resolve())
    assert "report_location" not in body["post_scan"]
