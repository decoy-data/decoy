"""V11: the run card and `--json` show every configured check, passes included."""

from __future__ import annotations

import json
from pathlib import Path

from tests.keyed_secret import secret_env
from tests.unit.run_validation._fixtures import BAD_CARDS, LEAK, LUHN, write_job
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
ENV = {"COLUMNS": "200", **secret_env()}


def _run(path: Path, *flags: str):
    return runner.invoke(app, ["run", str(path), *flags], env=ENV, catch_exceptions=False)


def test_a_passing_run_card_shows_the_checks_fact(tmp_path: Path) -> None:
    result = _run(write_job(tmp_path, [LUHN, LEAK]))
    assert result.exit_code == 0, result.output
    line = next(ln for ln in result.stdout.splitlines() if "Checks" in ln)
    assert "2 passed" in line


def test_a_passing_run_json_carries_a_result_for_every_check(tmp_path: Path) -> None:
    result = _run(write_job(tmp_path, [LUHN, LEAK]), "--json")
    assert result.exit_code == 0, result.output
    validation = json.loads(result.stdout)["validation"]
    assert validation["passed"] is True
    assert [r["validator"] for r in validation["results"]] == ["luhn", "leak_check"]
    first = validation["results"][0]
    assert first == {
        "validator": "luhn",
        "entry_index": 0,
        "status": "passed",
        "checked": [{"table": "customers", "column": "cc"}],
        "skipped": [],
        "failing_row_count": 0,
    }


def test_a_run_without_validators_has_no_checks_fact_and_no_member(tmp_path: Path) -> None:
    path = write_job(tmp_path, [])
    assert "Checks" not in _run(path).stdout
    assert "validation" not in json.loads(_run(path, "--json").stdout)


def test_a_failing_run_exits_3_and_names_the_failed_check(tmp_path: Path) -> None:
    result = _run(write_job(tmp_path, [LUHN], cards=BAD_CARDS))
    assert result.exit_code == 3, result.output
    assert "Checks" in result.output
    assert "1 failed: luhn customers.cc" in result.output
    assert BAD_CARDS[0] not in result.output


def test_a_failing_run_json_carries_the_same_member_in_the_error(tmp_path: Path) -> None:
    result = _run(write_job(tmp_path, [LUHN], cards=BAD_CARDS), "--json")
    assert result.exit_code == 3, result.output
    doc = json.loads(result.stdout)
    assert doc["validation"]["passed"] is False
    (entry,) = doc["validation"]["results"]
    assert entry["status"] == "failed" and entry["failing_row_count"] == 3
    assert BAD_CARDS[0] not in result.stdout


def test_a_skipped_check_shows_one_line_with_its_code(tmp_path: Path) -> None:
    path = write_job(tmp_path, [LUHN, {**LEAK, "columns": {"customers": ["cc"]}}])
    result = _run(path)
    assert result.exit_code == 0, result.output
    assert "1 passed, 1 skipped" in result.stdout
    assert "leak_check customers.cc skipped: leak_check_skip_passthrough" in result.stdout


def test_a_passing_leak_check_still_names_the_column_it_skipped(tmp_path: Path) -> None:
    both = {**LEAK, "columns": {"customers": ["email", "cc"]}}
    path = write_job(tmp_path, [both])
    result = _run(path)
    assert result.exit_code == 0, result.output
    assert "1 passed" in result.stdout
    assert "customers.cc" in result.stdout
    assert "leak_check_skip_passthrough" in result.stdout
    doc = json.loads(_run(path, "--json").stdout)
    (warning,) = doc["validation"]["warnings"]
    assert warning == {
        "code": "leak_check_column_not_checked",
        "table": "customers",
        "column": "cc",
        "reason": "leak_check_skip_passthrough",
    }


def test_chunked_with_validators_is_refused_before_any_output(tmp_path: Path) -> None:
    result = _run(write_job(tmp_path, [LUHN], cards=BAD_CARDS), "--chunked")
    assert result.exit_code == 1, result.output
    assert "validators" in result.output
    assert not (tmp_path / "out.csv").exists()
    assert BAD_CARDS[0] not in result.output


def test_a_failed_run_still_names_the_column_leak_check_skipped(tmp_path: Path) -> None:
    both = {**LEAK, "columns": {"customers": ["email", "cc"]}}
    path = write_job(tmp_path, [both, LUHN], cards=BAD_CARDS)
    result = _run(path)
    assert result.exit_code == 3, result.output
    assert "customers.cc not checked: leak_check_skip_passthrough" in result.output
    doc = json.loads(_run(path, "--json").stdout)
    (warning,) = doc["validation"]["warnings"]
    assert warning["column"] == "cc"
    assert warning["code"] == "leak_check_column_not_checked"
