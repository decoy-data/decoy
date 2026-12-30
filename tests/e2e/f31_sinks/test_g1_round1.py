"""F31 G1: four leaks, each from its reproduction."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT

ROOT = Path(__file__).resolve().parents[3]
CSV = ROOT / "tests/fixtures/qa_first_user/patients.csv"
runner = CliRunner()


def _all(result) -> str:
    return result.output + getattr(result, "stderr", "")


def test_tokenize_refuses_a_cyclic_alias_config_with_a_usage_error(tmp_path) -> None:
    cfg = tmp_path / "cycle.yaml"
    cfg.write_text("version: 2\ntables: &tables [*tables]\n", encoding="utf-8")
    result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db"), "--json"])
    assert result.exit_code == EXIT_INPUT
    assert not isinstance(result.exception, RecursionError)
    assert json.loads(result.stdout)["status"] == "error"


def test_integrity_mismatch_warning_never_shows_url_credentials(tmp_path) -> None:
    cfg = tmp_path / "mismatch.yaml"
    text = (ROOT / "examples/mask_example.yaml").read_text(encoding="utf-8")
    cfg.write_text(
        text.replace("path: ./input.csv", "path: https://reader:F31PW@example.test/input.csv"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app, ["report", "integrity", str(CSV), "--source", str(CSV), "--config", str(cfg), "--json"]
    )
    assert "F31PW" not in _all(result)


def test_fit_undeclared_columns_are_counted_not_named(tmp_path) -> None:
    src = tmp_path / "headerless.csv"
    src.write_text("f31@example.test,42\nsecond@example.test,43\n", encoding="utf-8")
    base = [
        "fit",
        "--has-header",
        str(src),
        "--epsilon",
        "1",
        "--delta",
        "1e-6",
        "--dp-text",
        "email",
        "--json",
    ]
    refused = runner.invoke(app, base)
    assert refused.exit_code == EXIT_INPUT
    assert json.loads(refused.stdout)["code"] == "dp_columns_omitted"
    assert "f31@example.test" not in _all(refused)
    allowed = runner.invoke(app, [*base, "--dp-allow-omit"])
    assert "omitting 2 undeclared source column(s)" in _all(allowed)
    assert "f31@example.test" not in _all(allowed)


def test_joint_operand_is_never_echoed() -> None:
    fit = runner.invoke(
        app, ["fit", "--has-header", str(CSV), "--joint", "visit_date=1974-03-12", "--json"]
    )
    assert fit.exit_code == EXIT_INPUT
    body = json.loads(fit.stdout)
    assert body["code"] == "dp_usage_joint_spec_invalid"
    assert body["error"] == "--joint expects 'colA,colB'."
    fid = runner.invoke(
        app,
        ["report", "fidelity", str(CSV), str(CSV), "--joint", "visit_date=1974-03-12", "--json"],
    )
    assert fid.exit_code == EXIT_INPUT
    assert "1974-03-12" not in _all(fit) + _all(fid)


def test_dp_fit_success_reports_an_omission_count_never_a_label(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("decoy_engine.quality.check_dp_fit_request", lambda *a, **k: None)
    fake = {
        "schema_version": "distribution-snapshot/v1",
        "row_count": 2,
        "columns": {"active": {"kind": "categorical", "carrier": "text"}},
        "joints": [],
        "dp": {"schema": "dps-marginal/v3", "epsilon_total": 1.0, "delta_total": 1e-6},
    }
    monkeypatch.setattr("decoy_engine.quality.dp.fit_dp_snapshot", lambda *a, **k: fake)
    src = tmp_path / "input.csv"
    src.write_text("active,f31@example.test\ninactive,second@example.test\n", encoding="utf-8")
    result = runner.invoke(
        app,
        [
            "fit", "--has-header", str(src), "--epsilon", "1", "--delta", "1e-6", "--dp-text", "active",
            "--dp-allow-omit", "--output", str(tmp_path / "snap.json"), "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, _all(result)
    body = json.loads(result.stdout)
    assert body["omitted_column_count"] == 1
    assert "omitted_columns" not in body
    assert "f31@example.test" not in _all(result)
