"""AC1d: a credential URL in a name position never reaches a check, a location or a loader error.

Each case plants a URL with a user and a password where the config or the program puts a word of
its own: the connector in a `.decoy` file, and a `sources` key. The password must be absent from
the human report and from `--json`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from tests.csv_sources import csv_source

PW = "DECOY_CANARY_F31_4W8D"
URL = f"https://user:prefix.{PW}.suffix@example.org/data"
runner = CliRunner()


def _both(argv: list[str]) -> tuple[Result, Result]:
    return (
        runner.invoke(app, [*argv, "--json"]),
        runner.invoke(app, argv),
    )


def _config(tmp_path: Path, source_key: str, source: dict[str, object] | None = None) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {source_key: source if source is not None else csv_source(src)},
        "tables": [{"name": "customers", "columns": [{"name": "email", "strategy": "redact"}]}],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def test_an_unknown_connector_word_in_a_program_is_withheld(tmp_path: Path) -> None:
    program = tmp_path / "p.decoy"
    program.write_text(
        "decoy 1\npipeline nightly {\n  seed 42\n"
        f'  mask customers from \'{URL}\'("in.csv") to csv("out.csv") {{\n'
        "    email : redact\n  }\n}\n",
        encoding="utf-8",
    )
    as_json, human = _both(["validate", "preflight", str(program)])
    assert as_json.exit_code != 0
    for result in (as_json, human):
        assert PW not in result.output
        assert "lang.unknown_connector" in result.output or "unknown_connector" in result.output
    assert "<withheld>" in as_json.output


def test_a_source_key_with_credentials_is_withheld_in_names_and_locations(
    tmp_path: Path,
) -> None:
    config = _config(
        tmp_path, URL, {"type": "file", "path": "missing.csv", "format": "csv", "has_header": True}
    )
    as_json, human = _both(["validate", "preflight", str(config)])
    for result in (as_json, human):
        assert PW not in result.output
    # A credential source key is refused where it enters, so no check names it.
    doc = json.loads(as_json.output)
    assert as_json.exit_code != 0 and "config.table_name_refused" in as_json.output
    assert not [c for c in doc.get("checks", []) if c["name"].startswith("source.")]


def test_a_remote_source_key_with_credentials_is_withheld_in_the_gate(tmp_path: Path) -> None:
    config = _config(tmp_path, URL, {"type": "s3", "bucket": "b", "key": "k", "format": "csv"})
    as_json, human = _both(["validate", str(config)])
    for result in (as_json, human):
        assert PW not in result.output


@pytest.mark.parametrize("verdict", ["UNKNOWN"])
def test_an_unknown_capacity_does_not_blame_the_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    import decoy_engine.execution as engine_execution
    from decoy_engine import CapacityEstimate, CapacityVerdict

    estimate = CapacityEstimate(
        verdict=getattr(CapacityVerdict, verdict),
        code=None,
        needed_bytes=None,
        available_bytes=None,
        route="full_frame",
        message=f"{URL}",
    )
    monkeypatch.setattr(engine_execution, "estimate_job_capacity", lambda *_a, **_k: estimate)
    config = _config(tmp_path, "customers")
    as_json, human = _both(["validate", "preflight", str(config)])
    for result in (as_json, human):
        assert PW not in result.output
        assert "route is not confirmed" not in result.output
    assert "not checked -- Capacity could not be determined for this job." in " ".join(
        human.output.split()
    )


def test_a_repeated_option_key_in_a_program_is_withheld(tmp_path: Path) -> None:
    program = tmp_path / "p.decoy"
    program.write_text(
        "decoy 1\npipeline nightly {\n  seed 42\n"
        f"  mask customers from csv(\"in.csv\", '{URL}': 1, '{URL}': 2) to csv(\"out.csv\") {{\n"
        "    email : redact\n  }\n}\n",
        encoding="utf-8",
    )
    as_json, human = _both(["validate", "preflight", str(program)])
    for result in (as_json, human):
        assert PW not in result.output
    assert "option_repeated" in as_json.output


def test_a_schema_error_under_a_source_key_is_withheld(tmp_path: Path) -> None:
    config = _config(tmp_path, URL, {"type": "file", "format": "csv"})
    as_json, human = _both(["validate", "preflight", str(config)])
    gate_json, gate_human = _both(["validate", str(config)])
    for result in (as_json, human, gate_json, gate_human):
        assert PW not in result.output


def _target_config(tmp_path: Path, path: str, fmt: str = "csv") -> Path:
    config = _config(tmp_path, "customers")
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["targets"] = {URL: {"type": "file", "format": fmt, "path": path}}
    doc["tables"][0]["name"] = URL
    doc["sources"] = {URL: next(iter(doc["sources"].values()))}
    config.write_text(yaml.dump(doc), encoding="utf-8")
    return config


def test_a_layout_refusal_under_a_target_key_is_withheld(tmp_path: Path) -> None:
    config = _target_config(tmp_path, "../out.csv")
    for argv in (["validate", "preflight", str(config)], ["validate", str(config)]):
        as_json, human = _both(argv)
        for result in (as_json, human):
            assert PW not in result.output


def test_a_format_mismatch_under_a_target_key_is_withheld(tmp_path: Path) -> None:
    config = _target_config(tmp_path, str(tmp_path / "out.parquet"))
    as_json, human = _both(["validate", str(config)])
    for result in (as_json, human):
        assert PW not in result.output
    # The credential key is refused at load, before any format or suffix check.
    assert "config.table_name_refused" in as_json.output, as_json.output


def test_an_overwrite_warning_under_a_target_key_is_withheld(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "out.csv").write_text("email\n", encoding="utf-8")
    config = _target_config(tmp_path, "out.csv")
    as_json, human = _both(["validate", str(config), "--out-dir", str(tmp_path / "out")])
    for result in (as_json, human):
        assert PW not in result.output


def test_a_needs_profile_column_name_is_withheld(tmp_path: Path) -> None:
    config = _config(tmp_path, "customers")
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["tables"][0]["columns"] = [
        {"name": URL, "strategy": "faker", "provider": "person_email", "cardinality_mode": "unique"}
    ]
    config.write_text(yaml.dump(doc), encoding="utf-8")
    for argv in (["validate", str(config)], ["validate", "preflight", str(config)]):
        as_json, human = _both(argv)
        for result in (as_json, human):
            assert PW not in result.output


def test_a_quoted_connector_with_a_comma_is_one_withheld_word(tmp_path: Path) -> None:
    program = tmp_path / "p.decoy"
    program.write_text(
        "decoy 1\npipeline nightly {\n  seed 42\n"
        '  mask customers from \'violet, amber\'("in.csv") to csv("out.csv") {\n'
        "    email : redact\n  }\n}\n",
        encoding="utf-8",
    )
    as_json, human = _both(["validate", "preflight", str(program)])
    for result in (as_json, human):
        assert "violet" not in result.output and "amber" not in result.output
    assert "unknown_connector" in as_json.output


def test_a_namespace_key_in_convert_is_withheld(tmp_path: Path) -> None:
    config = _config(tmp_path, "customers")
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["namespaces"] = {URL: {"declared_by": []}}
    config.write_text(yaml.dump(doc), encoding="utf-8")
    result = runner.invoke(app, ["convert", str(config)])
    assert result.exit_code != 0
    assert PW not in result.output
    # The engine refuses such a name when it loads the config, so `convert` has no place to show.
    assert "[lang.not_convertible]" in result.output


def test_a_source_keyed_bearer_is_withheld_in_the_message(tmp_path: Path) -> None:
    """The typed message slot applies the same rule as the location."""
    key = "Bearer abcdef.abcdefghijklmnop"
    config = _config(
        tmp_path, key, {"type": "file", "path": "missing.csv", "format": "csv", "has_header": True}
    )
    as_json, human = _both(["validate", "preflight", str(config)])
    for result in (as_json, human):
        assert "abcdefghijklmnop" not in result.output, result.output
