"""The memory notice of a job that holds its data: once on stderr, once in every run record.

The engine sends it when a job may need more memory than the computer or container has. These
tests give the engine a very small limit, so an ordinary shuffle job is such a job.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_OK
from tests.e2e.run_progress.test_run_progress_events import _csv, _write, csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, mask_secret  # noqa: F401

runner = CliRunner()
CODE = "memory_may_not_fit"
SAID = "Memory: this job may need about"
_LIMIT = "decoy_engine.execution.pipeline._memory_notice.memory_limit"


@pytest.fixture(autouse=True)
def _here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mask_secret: str) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_LIMIT, lambda: (1024, False))


def _shuffle(tmp_path: Path) -> dict[str, Any]:
    src = _csv(tmp_path / "people.csv", ["pid", "email"], 50)
    return {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": csv_source(src)},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "pid", "strategy": "shuffle"},
                    {"name": "email", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": "people_out.csv"}},
    }


def _run(tmp_path: Path, command: list[str], *flags: str) -> Any:
    config = str(_write(tmp_path, _shuffle(tmp_path)))
    return runner.invoke(app, [*command, config, *flags])


def _said(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(SAID)]


def test_the_run_says_it_once_and_goes_on(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"])
    assert result.exit_code == EXIT_OK, result.output
    assert len(_said(result.stderr)) == 1, result.stderr
    assert "Warnings" in result.output


def test_json_carries_it_once_among_the_warnings(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert len(_said(result.stderr)) == 1
    document = json.loads(result.stdout)
    [warning] = [w for w in document["warnings"] if w["code"] == CODE]
    assert warning["message"].startswith(SAID)


def test_the_run_result_carries_it_once(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"])
    assert result.exit_code == EXIT_OK, result.output
    [stored] = list(tmp_path.rglob("run-result.json"))
    warnings = json.loads(stored.read_text(encoding="utf-8"))["warnings"]
    assert [w["code"] for w in warnings].count(CODE) == 1


def test_quiet_says_nothing_on_stderr(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--quiet")
    assert result.exit_code == EXIT_OK, result.output
    assert _said(result.stderr) == []


def test_a_job_that_fits_says_nothing(tmp_path: Path) -> None:
    result = _run(tmp_path, ["run"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert SAID not in result.output
    assert CODE not in result.stdout


def test_explain_plan_shows_the_same_assessment(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--explain-plan", "--json")
    assert result.exit_code == EXIT_OK, result.output
    plan = json.loads(result.stdout)["execution_plan"]
    assert plan["memory_notice_due"] is True
    assert plan["memory"]["limit_bytes"] == 1024
    human = _run(tmp_path, ["run"], "--explain-plan")
    assert SAID in human.output, human.output


def test_validate_warns_with_the_same_sentence(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["validate"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert result.stdout.count(SAID) == 1, result.stdout


def test_a_linked_job_over_the_limit_is_refused_with_its_own_text(
    tmp_path: Path, small: None
) -> None:
    # Parquet footers give the row counts, so the input alone is proven to be over the limit.
    ids = [str(i) for i in range(400)]
    pq.write_table(pa.table({"pid": ids}), tmp_path / "parent.parquet")
    pq.write_table(pa.table({"pid": ids, "note": ids}), tmp_path / "child.parquet")
    key = {"name": "pid", "strategy": "hash", "namespace": "p", "deterministic": True}
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {
            name: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{name}.parquet")}
            for name in ("parent", "child")
        },
        "tables": [
            {"name": "parent", "columns": [key]},
            {"name": "child", "columns": [key, {"name": "note", "strategy": "redact"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["pid"]},
                "children": [{"table": "child", "columns": ["pid"]}],
                "namespace": "p",
                "orphan_policy": "preserve",
            }
        ],
        "targets": {
            name: {"type": "file", "format": "csv", "path": f"{name}_out.csv"}
            for name in ("parent", "child")
        },
    }
    result = runner.invoke(app, ["run", str(_write(tmp_path, config)), "--fidelity"])
    assert result.exit_code == EXIT_CAPACITY, result.output
    assert "linked tables alone is larger than the memory" in result.output
