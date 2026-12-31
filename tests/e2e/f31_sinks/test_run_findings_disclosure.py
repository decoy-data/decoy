"""A run that ends with findings (exit 4) keeps operand text off every output surface.

Rules consulted: universal, testing, cross-cutting-concerns.

The enforced completion path (`--check-output-enforce` with failed checks) never enters the
error arm, so it needs its own disclosure decision. Each case names the config and the
`--result` file after a marker and checks stdout, stderr, the `--json` document, the result file
and the captured notification event. A control keeps the ordinary success output.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

MARKER = "f31marker"
runner = CliRunner()


def _leaky(tmp_path: Path, name: str) -> Path:
    src = tmp_path / "lin.csv"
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
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "lout.csv")}},
    }
    path = tmp_path / name
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _capture(monkeypatch) -> list[dict]:
    sent: list[dict] = []
    monkeypatch.setattr(
        "decoy.notify.send_webhook", lambda url, event, **_: (sent.append(event), (True, None))[1]
    )
    return sent


_HOOK = "webhook:https://hooks.example.com/x"


def test_enforced_findings_json_names_no_config_operand(tmp_path: Path, monkeypatch) -> None:
    cfg = _leaky(tmp_path, f"{MARKER}_leaky.yaml")
    out = tmp_path / "res.json"
    sent = _capture(monkeypatch)
    args = ["run", str(cfg), "--json", "--check-output-enforce", "--result", str(out)]
    result = runner.invoke(app, [*args, "--notify", _HOOK, "--notify-on", "always"])
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    written = out.read_text(encoding="utf-8")
    for text in (result.stdout, result.stderr, written, json.dumps(sent)):
        assert MARKER not in text.lower()
    # The verdict and the identity of the config stay: only the operand name goes.
    assert body["status"] == "findings" and body["config"] is None
    assert [c["code"] for c in body["report"]["failed_checks"]] == ["leakage"]
    config = body["result"]["config"]
    assert config["name"] is None and config["file_sha256"] and config["semantic_hash"]
    assert body["result"] == json.loads(written)
    assert (tmp_path / "lout.csv").exists()
    assert len(sent) == 1 and sent[0]["config"] is None


def test_enforced_findings_human_run_names_no_operand(tmp_path: Path, monkeypatch) -> None:
    cfg = _leaky(tmp_path, f"{MARKER}_leaky.yaml")
    monkeypatch.chdir(tmp_path)
    sent = _capture(monkeypatch)
    args = ["run", str(cfg), "--check-output-enforce", "--result", f"{MARKER}.json"]
    result = runner.invoke(app, [*args, "--notify", _HOOK, "--notify-on", "always"])
    assert result.exit_code == 4, result.output
    for text in (result.stdout, result.stderr, json.dumps(sent)):
        assert MARKER not in text.lower()
    assert "Result: written to the --result file" in result.stdout
    assert "Pipeline" not in result.stdout
    assert len(sent) == 1 and sent[0]["config"] is None


def test_a_clean_run_keeps_its_config_name_and_event(tmp_path: Path, monkeypatch) -> None:
    cfg = _leaky(tmp_path, f"{MARKER}_leaky.yaml")
    sent = _capture(monkeypatch)
    args = ["run", str(cfg), "--json", "--notify", _HOOK, "--notify-on", "always"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["config"] == str(cfg)
    assert body["result"]["config"]["name"] == cfg.name
    assert sent[0]["config"] == cfg.name
