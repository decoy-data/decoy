"""What one prod-sim job may not do to another: records, run folders and captured output.

Driven through the same stub venv as `test_run.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from scripts.qa.prodsim import _isolation, _judge, run
from scripts.qa.sweep import RefusalSet
from tests.unit.qa.prodsim.records import record_pair
from tests.unit.qa.prodsim.test_run import (
    RUN_ID,
    _state,
    both,
    failed_jobs,
    node,
    results,
    start,
    write_table,
)

__all__ = ["node"]  # the fixture, used by name


def test_crossed_evidence_links_fail(node: Path) -> None:
    verdicts = {
        job: _judge.Verdict({}, (), {"result": {"invocation_id": job}}, None, {})
        for job in ("one", "two")
    }
    for records, wrong in [
        ([*record_pair("one"), *record_pair("two")], set()),
        ([*record_pair("one", "two"), *record_pair("two", "one")], {"one", "two"}),
    ]:
        library = _isolation.LibraryState(True, records)
        assert _isolation._record_problems(verdicts, library) == wrong


@pytest.mark.parametrize(
    "name",
    ["20260101T000000000000Z-a", "a", "0-abcdef01", "20260101T000000000000Z-abcdef012"],
)
def test_a_folder_that_is_not_a_run_id_fails(node: Path, name: str) -> None:
    envelope = {"result": {"invocation_id": "abcdef01-2345-6789-abcd-ef0123456789"}}
    verdict = _judge.Verdict({}, (), envelope, node / name, {})
    assert _isolation.shared_ids({"job": verdict}) == {"job"}


def test_the_run_folder_is_under_the_declared_pipeline_name(node: Path) -> None:
    table = write_table(node, {"pipeline": "orders.yaml", "plan": {"name": "ledger"}})
    [job] = _judge.load_jobs(table)
    for name, own in (("ledger", True), ("orders", False)):
        stated = {"output_dir": str(node / "out" / name / RUN_ID)}
        assert (_judge._run_folder(job, stated, node) is not None) is own


@pytest.mark.parametrize(
    "text",
    [
        "12345",
        '{"zip": 12345}',
        '{"zip": 12345.0}',
        "[12345]",
        '{"rows": [12345]}',
        # A count's name elsewhere in a document does not make its number a count.
        '{"diagnostic": {"error": 12345}}',
        '{"diagnostic": {"rows": 12345}}',
        '{"result": {"tables": [{"rows": 12345}]}}',
        'started\n{"zip": 12345}\n',
    ],
)
def test_a_number_outside_a_count_field_is_a_value(node: Path, text: str) -> None:
    refusal = RefusalSet.build(["12345"])
    done = SimpleNamespace(stdout=text, stderr="")
    states = run._keep_captures(node, done, refusal, "k" * 64)  # type: ignore[arg-type]
    assert states["stdout"] == "source-value"
    assert not (node / "stdout").exists()


@pytest.mark.parametrize("text", ["12345.0", '{"zip": 12345.0}', "1.2345e4", '{"rows": 12345.0}'])
def test_a_number_is_searched_as_it_is_spelled(node: Path, text: str) -> None:
    spelled = text.rstrip("}").rpartition(" ")[2]
    assert _state("stdout", text, spelled) == "source-value"


@pytest.mark.parametrize(
    "doc",
    [
        {"rows": 12345},
        {"tables": [{"rows": 12345}]},
        {"result": {"tables": [{"rows_out": 12345, "row_errors": 12345}]}},
        {"result": {"warnings": [{"count": 12345}]}},
        {
            "result": {
                "checks": [
                    {"counts": {"pass": 12345, "warning": 12345, "fail": 12345, "error": 12345}}
                ]
            }
        },
    ],
)
def test_a_count_field_of_a_run_summary_may_hold_any_number(doc: dict[str, Any]) -> None:
    assert _state("stdout", json.dumps(doc), "12345") == "kept"


def test_a_capture_is_searched_for_the_values_of_every_tier(
    node: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = node / "other"
    other.mkdir()
    (other / "patients.csv").write_text("FIRST\nWendeline-Vex-4410\n")
    tiers = {"m": node / "tier", "l": other}
    monkeypatch.setattr(run, "build_tier", lambda name, corpus: tiers[name])
    rows = [{"plan": {"says": "Wendeline-Vex-4410"}}, {"tier": "l"}]
    assert start(node, *rows) == 1
    assert failed_jobs(node) == {"job-1": both("captures"), "job-2": set()}
    assert results(node)["refusal_values"] == {"l": 1, "m": 1}
