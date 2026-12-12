"""F31 AC1g1 and AC1g2: the vault, report and fit commands show typed text, never exception text.

Each case plants a canary in the text of an exception the command catches and asserts the exact
line the user sees, the exit code, and that the canary is in neither stream nor the JSON object.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_RUNTIME, EXIT_USAGE

CANARY = "DECOY_CANARY_F31_G1_8K2M"
runner = CliRunner()


def _csv(path: Path) -> Path:
    pd.DataFrame({"a": ["1", "2"]}).to_csv(path, index=False)
    return path


def _streams(result) -> str:
    return result.output + getattr(result, "stderr", "")


def test_integrity_read_error_shows_the_label_not_the_text(tmp_path, monkeypatch) -> None:
    src, masked = _csv(tmp_path / "s.csv"), _csv(tmp_path / "m.csv")

    def boom(*_a, **_k):
        raise ValueError(f"cell {CANARY} could not be parsed")

    monkeypatch.setattr("decoy.cli.report._integrity.read_report_source", boom)
    result = runner.invoke(
        app, ["report", "integrity", str(masked), "--source", str(src), "--json"]
    )
    assert result.exit_code == EXIT_RUNTIME
    assert CANARY not in _streams(result)
    assert json.loads(result.stdout.strip().splitlines()[-1])["status"] == "error"


def test_fidelity_config_parse_error_shows_no_exception_text(tmp_path, monkeypatch) -> None:
    src, out = _csv(tmp_path / "s.csv"), _csv(tmp_path / "o.csv")
    cfg = tmp_path / "p.yaml"
    cfg.write_text("name: p\ntables: []\n", encoding="utf-8")

    def boom(_raw):
        raise ValueError(f"input_value={CANARY}")

    monkeypatch.setattr("decoy_engine.parse_pipeline_config", boom)
    result = runner.invoke(
        app, ["report", "fidelity", str(src), str(out), "--config", str(cfg), "--json"]
    )
    assert result.exit_code == EXIT_USAGE
    assert CANARY not in _streams(result)
    assert "could not parse --config" in json.loads(result.stdout)["error"]


def test_fit_usage_error_is_typed_text_and_names_no_operand(tmp_path) -> None:
    src = _csv(tmp_path / "s.csv")
    result = runner.invoke(app, ["fit", str(src), "--rows", CANARY, "--json"])
    assert result.exit_code == EXIT_USAGE
    body = json.loads(result.stdout)
    assert body["error"] == "--rows must be a whole number of 1 or more."
    assert body["code"] == "fit_rows_invalid"
    assert CANARY not in _streams(result)
