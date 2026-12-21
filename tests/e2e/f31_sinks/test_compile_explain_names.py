"""AC1e: `validate compile` prints no raw table or column name and no profile parse text.

Each case plants a credential URL where the config names a table, a column or a profile. The
password must be absent from the human output and from `--json`, and a bare name still shows.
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
    # A credential table name never reaches a compile: it is refused where it enters (round 11).
    assert "config.table_name_refused" in as_json.output and as_json.exit_code != 0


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


# -- Codex round 1 on the combined slice ----------------------------------------------------


def test_a_credential_in_strategy_is_withheld_in_both_outputs(tmp_path: Path) -> None:
    """Finding 7. Mutation: show `col.get("strategy")` raw."""
    config = _config(tmp_path, "customers", "email")
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["tables"][0]["columns"][0]["strategy"] = URL
    config.write_text(yaml.dump(doc), encoding="utf-8")
    as_json, human = _both(["validate", "compile", str(config), "--explain"])
    for result in (as_json, human):
        assert PW not in result.output, result.output


def _generate_config(tmp_path: Path) -> Path:
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1},
        "tables": [
            {
                "name": "ids",
                "row_count": 3,
                "generate_columns": [{"name": "n", "type": "sequence", "start": 1}],
            },
            {
                "name": "links",
                "row_count": 3,
                "generate_columns": [
                    {
                        "name": "customer.id",
                        "type": "reference",
                        "reference_table": "ids",
                        "reference_column": "n",
                    },
                    {"name": "supplier.id", "type": "sequence", "start": 1},
                ],
            },
        ],
        "targets": {
            "ids": {"type": "file", "format": "csv", "path": str(tmp_path / "ids.csv")},
            "links": {"type": "file", "format": "csv", "path": str(tmp_path / "links.csv")},
        },
    }
    path = tmp_path / "gen.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def test_two_withheld_columns_keep_their_own_reference_row(tmp_path: Path) -> None:
    """Finding 8: only `customer.id` references `ids`; the `supplier.id` row stays blank."""
    result = runner.invoke(
        app, ["validate", "compile", str(_generate_config(tmp_path)), "--explain"]
    )
    assert result.exit_code == 0, result.output
    rows = [r for r in result.output.splitlines() if "<withheld>" in r]
    assert len(rows) == 2, result.output
    assert [("ids.n" in r) for r in rows] == [True, False], result.output


def test_an_empty_array_profile_keeps_the_json_error_envelope(tmp_path: Path) -> None:
    """Finding 9. Mutation: drop `TypeError` from the profile handler."""
    config = _config(tmp_path, "customers", "email")
    profile = tmp_path / "profile.json"
    profile.write_text("[]", encoding="utf-8")
    result = runner.invoke(
        app, ["validate", "compile", str(config), "--profile", str(profile), "--json"]
    )
    assert result.exit_code != 0
    doc = json.loads(result.output)
    assert doc["status"] == "error" and "did not parse as a Profile JSON" in doc["error"]


def test_a_compile_warning_prints_no_engine_prose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 1: the engine's warning text names a group; only a fixed line and a count show.

    Mutation: print `plan.plan_compile.warnings` items again."""
    import decoy.cli.gate as gate

    real = gate.compile_plan

    def with_warning(*args: object, **kwargs: object) -> object:
        plan = real(*args, **kwargs)
        object.__setattr__(plan.plan_compile, "warnings", [f"group grp_{PW} joins email"])
        return plan

    monkeypatch.setattr(gate, "compile_plan", with_warning)
    config = _config(tmp_path, "customers", "email")
    as_json, human = _both(["validate", "compile", str(config)])
    for result in (as_json, human):
        assert PW not in result.output, result.output
    assert "The plan compiled with a warning." in human.output
    assert json.loads(as_json.output)["compile_checks"]["warning_count"] == 1


def test_a_schema_error_under_a_dotted_source_key_never_prints_the_key(tmp_path: Path) -> None:
    """Finding 3 (a): `validate compile` hands the config to the schema boundary."""
    key = "abcdef.abcdefghijklmnop"
    config = _config(tmp_path, key, "email")
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["sources"][key]["bogus_key"] = 1
    config.write_text(yaml.dump(doc), encoding="utf-8")
    as_json, human = _both(["validate", "compile", str(config)])
    for result in (as_json, human):
        assert "abcdefghijklmnop" not in result.output, result.output
