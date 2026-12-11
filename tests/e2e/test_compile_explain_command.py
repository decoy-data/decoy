"""E2E tests for `decoy compile --explain` (SP-19b).

Covers:
  - compile --explain on a real recipe shows per-column strategy + params.
  - compile --explain --json has the expected structure.
  - Exit codes: 0 on success, EXIT_USAGE on bad config / missing file.
  - compile without --explain still compiles (plan summary only, no per-column dump).
  - Rationale field present and is HONEST (no guarantees -- just what was declared
    in config and what the compile checks verified).

TDD: these tests MUST be written before the implementation.
"""

from __future__ import annotations

import json as _json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()


# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------


def _minimal_config() -> dict:
    """Minimal V2 config that compiles cleanly."""
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": csv_source("/tmp/x.csv")},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "email", "strategy": "faker", "provider": "person_email"},
                    {"name": "ssn", "strategy": "redact"},
                    {"name": "account_number", "strategy": "hash", "namespace": "acct"},
                ],
            }
        ],
        "targets": {"customers": {"type": "file", "format": "csv", "path": "/tmp/y.csv"}},
    }


def _write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------


def test_compile_help_includes_explain_flag(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "compile", "--help"])
    assert result.exit_code == 0
    assert "--explain" in result.stdout


def test_compile_help_includes_examples(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "compile", "--help"])
    assert result.exit_code == 0
    assert "Examples:" in result.stdout


# ---------------------------------------------------------------------------
# compile --explain: happy path
# ---------------------------------------------------------------------------


def test_compile_explain_exits_0(tmp_path: Path) -> None:
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output


def test_compile_explain_shows_per_column_strategy(tmp_path: Path) -> None:
    """The explain output must show each column's resolved strategy."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    # All three column strategies must appear
    assert "faker" in result.output
    assert "redact" in result.output
    assert "hash" in result.output


def test_compile_explain_shows_provider_when_set(tmp_path: Path) -> None:
    """Provider name must appear for columns that declare one."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    assert "person_email" in result.output


def test_compile_explain_shows_column_names(tmp_path: Path) -> None:
    """All column names must appear in the output."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    assert "email" in result.output
    assert "ssn" in result.output
    assert "account_number" in result.output


def test_compile_explain_shows_table_name(tmp_path: Path) -> None:
    """Table name must appear in the explain output."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    assert "customers" in result.output


def test_compile_explain_shows_checks_passed(tmp_path: Path) -> None:
    """Compile checks section must appear in the output."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    # compile checks section must be present
    assert "unknown_provider" in result.output


def test_compile_explain_honesty_no_guarantee(tmp_path: Path) -> None:
    """The output must NOT claim to guarantee correctness, safety, or PII coverage.

    compile --explain explains decisions; it does not certify outcomes.
    """
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    lower = result.output.lower()
    # Must not make safety guarantees
    for phrase in ("guaranteed safe", "guarantees", "all pii covered", "certif"):
        assert phrase not in lower, (
            f"compile --explain must not claim '{phrase}'. It explains decisions, not outcomes."
        )


# ---------------------------------------------------------------------------
# compile --explain --json
# ---------------------------------------------------------------------------


def test_compile_explain_json_structure(tmp_path: Path) -> None:
    """--json output must have command, status, columns list."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert payload["command"] == "validate compile"
    assert payload["status"] == "ok"
    assert "tables" in payload
    assert len(payload["tables"]) == 1
    table = payload["tables"][0]
    assert "name" in table
    assert "columns" in table
    assert len(table["columns"]) == 3


def test_compile_explain_json_column_fields(tmp_path: Path) -> None:
    """Each column in --json output must have name, strategy, rationale."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    col = payload["tables"][0]["columns"][0]
    assert "name" in col
    assert "strategy" in col
    assert "rationale" in col


def test_compile_explain_json_rationale_is_declared_in_config(tmp_path: Path) -> None:
    """Rationale must say 'config' (user-declared), not 'auto-detected' etc."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    for col in payload["tables"][0]["columns"]:
        rationale = col["rationale"].lower()
        assert "config" in rationale, (
            f"Column '{col['name']}' rationale must say 'config' (user-declared). "
            f"Got: {col['rationale']!r}"
        )


def test_compile_explain_json_has_checks(tmp_path: Path) -> None:
    """--json output must have compile_checks with passed/skipped lists."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert "compile_checks" in payload
    cc = payload["compile_checks"]
    assert "passed" in cc
    assert "skipped" in cc
    assert isinstance(cc["passed"], list)
    assert "unknown_provider" in cc["passed"]


# ---------------------------------------------------------------------------
# compile without --explain: plan summary only (no per-column dump)
# ---------------------------------------------------------------------------


def test_compile_no_explain_exits_0(tmp_path: Path) -> None:
    """compile without --explain compiles and shows a plan summary."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path)])
    assert result.exit_code == 0, result.output


def test_compile_no_explain_shows_ok(tmp_path: Path) -> None:
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path)])
    assert result.exit_code == 0, result.output
    # Should indicate success
    lower = result.output.lower()
    assert "ok" in lower or "pass" in lower or "success" in lower


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


def test_compile_explain_missing_file_exits_nonzero(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "compile", str(tmp_path / "nope.yaml"), "--explain"])
    assert result.exit_code != 0


def test_compile_explain_invalid_yaml_exits_nonzero(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "pipeline.yaml"
    bad_yaml.write_text("{invalid yaml: [}", encoding="utf-8")
    result = runner.invoke(app, ["validate", "compile", str(bad_yaml), "--explain"])
    assert result.exit_code != 0


def test_compile_explain_json_quiet_mode(tmp_path: Path) -> None:
    """--quiet produces no stdout, exit 0."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _minimal_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--quiet"])
    assert result.exit_code == 0
    assert result.stdout == ""


# ---------------------------------------------------------------------------
# LOW-3: rationale distinguishes declared vs undeclared strategies
# ---------------------------------------------------------------------------


def _config_with_undeclared_column() -> dict:
    """Config with one column that has no strategy declared (strategy omitted)."""
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": csv_source("/tmp/x.csv")},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "email", "strategy": "faker", "provider": "person_email"},
                    # `none` is the strategy for "nothing declared"; the schema requires the key
                    {"name": "internal_id", "strategy": "none"},
                ],
            }
        ],
        "targets": {"customers": {"type": "file", "format": "csv", "path": "/tmp/y.csv"}},
    }


def test_compile_explain_undeclared_column_rationale(tmp_path: Path) -> None:
    """Columns with no declared strategy must report 'no strategy declared'.

    A column that omits 'strategy' gets strategy='none'. The rationale must
    honestly say 'no strategy declared' -- NOT 'declared in pipeline config'
    (which would be false: nothing was declared for that column).
    """
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _config_with_undeclared_column())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)

    cols = payload["tables"][0]["columns"]
    email_col = next(c for c in cols if c["name"] == "email")
    id_col = next(c for c in cols if c["name"] == "internal_id")

    # Declared column: rationale must mention 'config'
    assert "config" in email_col["rationale"].lower(), (
        f"email (strategy=faker) rationale must mention 'config'. Got: {email_col['rationale']!r}"
    )

    # Undeclared column: rationale must say 'no strategy declared', NOT 'config'
    assert "no strategy declared" in id_col["rationale"].lower(), (
        f"internal_id (no strategy) rationale must say 'no strategy declared'. "
        f"Got: {id_col['rationale']!r}"
    )
    assert "pipeline config" not in id_col["rationale"].lower(), (
        f"internal_id (no strategy) must not say 'declared in pipeline config'. "
        f"Got: {id_col['rationale']!r}"
    )


def test_compile_non_utf8_config_errors_cleanly(tmp_path: Path) -> None:
    """A non-UTF-8 config fails with the loader's `yaml.not_utf8`, not an uncaught
    UnicodeDecodeError traceback, and --json still emits an error envelope.

    Regression: narrowing the parse handler from `except Exception` to
    YAMLError/OSError once let UnicodeDecodeError (a ValueError) escape.
    """
    bad = tmp_path / "latin1.yaml"
    # 0xFF is not valid UTF-8; decoding the file raises UnicodeDecodeError.
    bad.write_bytes(b"version: 2\nname: caf\xe9\n")

    result = runner.invoke(app, ["validate", "compile", str(bad), "--json"])
    assert result.exit_code == 1  # EXIT_USAGE, not a crash
    payload = _json.loads(result.stdout)  # the --json envelope must still emit
    assert payload["status"] == "error"
    # The config loader's one refusal: its code and fixed text, no decoded byte, no traceback.
    assert payload["code"] == "yaml.not_utf8"
    assert payload["error"] == "Pipeline YAML is not UTF-8 text."


def test_compile_refuses_a_schema_invalid_config_and_writes_no_artifact(tmp_path: Path) -> None:
    """KEY-ONE C2b: compile runs the schema first, so a config `decoy run` refuses writes nothing."""
    cfg = tmp_path / "invalid.yaml"
    # No `version`, no `sources` and no `targets`: the schema refuses it; the raw compile did not.
    _write_yaml(
        cfg,
        {
            "global_settings": {"seed": 7},
            "tables": [{"name": "t", "columns": [{"name": "id", "strategy": "passthrough"}]}],
        },
    )
    fresh = tmp_path / "fresh.plan.json"
    kept = tmp_path / "kept.plan.json"
    kept.write_text("PRIOR", encoding="utf-8")

    for artifact in (fresh, kept):
        result = runner.invoke(
            app, ["validate", "compile", str(cfg), "--output", str(artifact), "--json"]
        )
        assert result.exit_code == 1, result.output
        assert _json.loads(result.stdout)["status"] == "error"
    assert not fresh.exists()
    assert kept.read_text(encoding="utf-8") == "PRIOR"


def test_compile_hash_is_the_validated_dump_hash_the_run_records(tmp_path: Path) -> None:
    """KEY-ONE C2b: the compile hash covers the validated dump, as `decoy run` records it."""
    from decoy_engine import parse_pipeline_config, pipeline_config_hash

    config = _minimal_config()
    cfg = tmp_path / "pipeline.yaml"
    _write_yaml(cfg, config)
    result = runner.invoke(app, ["validate", "compile", str(cfg), "--no-profile", "--json"])
    assert result.exit_code == 0, result.output
    dump = parse_pipeline_config(config).model_dump()
    assert _json.loads(result.stdout)["pipeline_config_hash"] == pipeline_config_hash(dump)


def _vault_string_false_config() -> dict:
    config = _minimal_config()
    config["tables"][0]["columns"].append(
        {"name": "note", "strategy": "passthrough", "vault": "false"}
    )
    return config


def test_compile_explain_json_reads_validated_vault(tmp_path: Path) -> None:
    """A `vault: "false"` string is Boolean false in the validated config, so explain shows false."""
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _vault_string_false_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain", "--json"])
    assert result.exit_code == 0, result.output
    cols = _json.loads(result.stdout)["tables"][0]["columns"]
    note = next(c for c in cols if c["name"] == "note")
    assert note["vault"] is False


def test_compile_explain_terminal_reads_validated_vault(tmp_path: Path) -> None:
    config_path = tmp_path / "pipeline.yaml"
    _write_yaml(config_path, _vault_string_false_config())
    result = runner.invoke(app, ["validate", "compile", str(config_path), "--explain"])
    assert result.exit_code == 0, result.output
    note_line = next(ln for ln in result.output.splitlines() if "note" in ln)
    assert "no" in note_line
    assert "yes" not in note_line
