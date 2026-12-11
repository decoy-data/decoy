"""AC1e: `validate compile` prints no raw table or column name and no profile parse text.

Each case plants a credential URL where the config names a table, a column or a profile. The
password must be absent from the human output and from `--json`, and a bare name still shows.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from tests.csv_sources import csv_source

PW = "DECOY_CANARY_F31_9Q3M"
URL = f"https://user:prefix.{PW}.suffix@example.org/data"
runner = CliRunner()


def _config(tmp_path: Path, table: str, column: str, **extra: object) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({column: ["a@b.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {table: csv_source(src)},
        "tables": [{"name": table, "columns": [{"name": column, "strategy": "redact", **extra}]}],
        "targets": {table: {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _both(argv: list[str]) -> tuple[Result, Result]:
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def test_explain_withholds_a_credential_table_and_column(tmp_path: Path) -> None:
    config = _config(tmp_path, URL, URL)
    as_json, human = _both(["validate", "compile", str(config), "--explain"])
    for result in (as_json, human):
        assert PW not in result.output, result.output
    assert "<withheld>" in as_json.output and as_json.exit_code == 0


def test_explain_still_shows_a_bare_name(tmp_path: Path) -> None:
    config = _config(tmp_path, "customers", "email")
    as_json, _ = _both(["validate", "compile", str(config), "--explain"])
    doc = json.loads(as_json.output)
    assert doc["tables"][0]["name"] == "customers"
    assert doc["tables"][0]["columns"][0]["name"] == "email"


def test_no_profile_refusal_withholds_the_unique_column(tmp_path: Path) -> None:
    config = _config(tmp_path, URL, URL, cardinality_mode="unique")
    as_json, human = _both(["validate", "compile", str(config)])
    for result in (as_json, human):
        assert PW not in result.output, result.output
    assert as_json.exit_code != 0


def test_a_profile_that_does_not_parse_prints_no_parser_text(tmp_path: Path) -> None:
    config = _config(tmp_path, "customers", "email")
    profile = tmp_path / "profile.json"
    profile.write_text(f'{{"{PW}": ', encoding="utf-8")
    as_json, human = _both(["validate", "compile", str(config), "--profile", str(profile)])
    for result in (as_json, human):
        assert PW not in result.output, result.output
        assert "did not parse as a Profile JSON" in result.output
