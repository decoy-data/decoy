"""Findings reached by an exception, a withheld completion and the report overrides.

Rules consulted: universal, testing, cross-cutting-concerns.

Each case names the config after a marker, asks for a notification on every outcome and checks
stdout, stderr, the parsed `--json` document, the stored result and the captured event: one send,
with a null config. The verdict (exit 4, findings), the checks and the available config hashes
stay. Report files are resolved from the invocation and read back, never matched by existence.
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
from tests.e2e.integrity._fixtures import blocked_error, sha256
from tests.e2e.integrity._fixtures import write_pipeline as integrity_pipeline
from tests.e2e.pre_scan_run._fixtures import write_pipeline as pre_scan_pipeline
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

MARKER = "f31marker"
HOOK = "webhook:https://hooks.example.com/x"
FAIL = {"detectors": ["regex"], "on_findings": "fail"}
runner = CliRunner()
posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)


def _capture(monkeypatch) -> list[dict]:
    sent: list[dict] = []
    monkeypatch.setattr(
        "decoy.notify.send_webhook", lambda url, event, **_: (sent.append(event), (True, None))[1]
    )
    return sent


def _quiet(result, sent: list[dict], *extra: str) -> None:
    """No marker on any surface, and the one event carries no config."""
    for text in (result.stdout, result.stderr, json.dumps(sent), *extra):
        assert MARKER not in text.lower()
    assert len(sent) == 1 and sent[0]["config"] is None


def _findings(body: dict) -> dict:
    """The result document of a findings run: its verdict and the hashes that identify the config."""
    document = body["result"]
    assert document["status"] == "findings" and document["exit_code"] == 4
    config = document["config"]
    assert config["name"] is None and config["file_sha256"] and config["semantic_hash"]
    return document


def test_a_pre_scan_block_names_no_operand(tmp_path: Path, monkeypatch) -> None:
    cfg = pre_scan_pipeline(
        tmp_path, name=f"{MARKER}.yaml", pre_scan=FAIL, email="passthrough", ssn="passthrough"
    )
    sent = _capture(monkeypatch)
    result = runner.invoke(
        app, ["run", str(cfg), "--json", "--notify", HOOK, "--notify-on", "always"]
    )
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout.strip().splitlines()[-1])
    _quiet(result, sent)
    assert body["status"] == "findings" and body["code"] == "uncovered_pii_blocked"
    assert "config" not in body or body["config"] is None
    document = _findings(body)
    check = document["checks"][0]
    assert check["id"] == "pre_scan" and check["blocking"] is True
    assert [f["column"] for f in body["pre_scan"]["findings"]] == ["email", "ssn"]
    assert sent[0]["status"] == "findings"


def test_a_post_scan_block_names_no_operand(tmp_path: Path, monkeypatch) -> None:
    cfg = integrity_pipeline(tmp_path, notes=True, name=f"{MARKER}.yaml")
    sent = _capture(monkeypatch)
    args = ["run", str(cfg), "--json", "--notify", HOOK, "--notify-on", "always"]
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        result = runner.invoke(app, args)
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    _quiet(result, sent)
    assert body["status"] == "findings" and body["code"] == "post_scan.ner_blocked"
    document = _findings(body)
    # The engine raised before any of its checks ran, so only the check before the run is
    # listed; the verdict still holds.
    assert [c["id"] for c in document["checks"]] == ["pre_scan"]
    # The report was written beside the first target and says which config it checked.
    report = tmp_path / "masked" / f"{MARKER}.post-scan.json"
    assert json.loads(report.read_text(encoding="utf-8"))["config_sha256"] == sha256(
        cfg.read_bytes()
    )
    assert body["post_scan"]["report"] is None
    assert body["post_scan"]["report_location"]["kind"] == "default_report"


def _leaky_project(tmp_path: Path) -> tuple[Path, Path]:
    """A project member whose masked column leaks its source into a run-folder target."""
    import pandas as pd

    from tests.csv_sources import csv_source

    root = tmp_path / f"{MARKER}_proj"
    root.mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    src = root / "lin.csv"
    pd.DataFrame({"code": ["AAAAA", "AAA", "BBBBB"]}).to_csv(src, index=False)
    column = {
        "name": "code",
        "strategy": "truncate",
        "provider": "person_email",
        "namespace": "ns",
        "provider_config": {"length": 3},
    }
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [column]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "lout.csv"}},
    }
    yml = root / "pipelines" / "orders" / "pipeline.yaml"
    yml.parent.mkdir(parents=True)
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root, yml


@posix
def test_a_withheld_completion_names_no_operand_and_claims_no_target(
    tmp_path: Path, monkeypatch
) -> None:
    root, yml = _leaky_project(tmp_path)
    sent = _capture(monkeypatch)
    args = ["run", str(yml), "--json", "--check-output-enforce", "--notify", HOOK]
    result = runner.invoke(app, [*args, "--notify-on", "always"])
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    _quiet(result, sent)
    # A completion, not an error: the run finished and its delivery was withheld.
    assert body["status"] == "findings" and body["config"] is None
    assert [c["code"] for c in body["report"]["failed_checks"]] == ["leakage"]
    document = _findings(body)
    assert "outputs" not in body and "output_dir" not in body
    assert not list((root / "out").rglob("lout.csv"))
    from decoy_engine import reasons

    assert str(reasons.decoy.DELIVERY_WITHHELD) in json.dumps(document)
    assert [t["name"] for t in document["tables"]] == ["t"]
