"""Prod-sim jobs whose burst run is under a memory limit of its own (`_memory.py`)."""

from __future__ import annotations

import signal
from pathlib import Path
from typing import Any

import pytest
from scripts.bench import supervise
from scripts.qa.prodsim import _judge, _memory, run
from tests.unit.qa.prodsim._stub import failed, refused, results, start

GIVEN = [{"code": "memory_may_not_fit", "table": None, "column": None, "count": 1}]
MIB = 1 << 20


def silent(**plan: object) -> dict[str, Any]:
    """A job with room: twice its own peak, and no warning."""
    route = {"execution_mode": "sequential"}
    row = {"expect_route": "sequential", "memory_limit_peaks": 2, "memory_expect": "silent"}
    return {**row, "plan": {"route": route, **plan}}


def noticing(**plan: object) -> dict[str, Any]:
    """A job at a fixed limit that must carry the warning and state that limit."""
    route = {"execution_mode": "sequential"}
    row = {"expect_route": "sequential", "memory_limit_mib": 256, "memory_expect": "notice"}
    return {**row, "plan": {"route": route, "warnings": GIVEN, **plan}}


def test_a_notice_job_that_carries_the_warning_and_its_limit_passes(node: Path) -> None:
    assert start(node, noticing()) == 0
    burst = results(node)["jobs"][0]["burst"]
    assert burst["scope_memory_max_bytes"] == 256 * MIB
    assert burst["memory_notice"] == "given"
    assert burst["plan_limit_bytes"] == 256 * MIB and burst["plan_notice_due"] is True


@pytest.mark.serial  # it reads the measured memory peak of the stub
def test_a_silent_job_with_room_passes_at_twice_its_peak(node: Path) -> None:
    assert start(node, silent(), {}) == 0
    job, other = results(node)["jobs"]
    assert job["burst"]["scope_memory_max_bytes"] == 2 * job["serial"]["peak_rss_bytes"] > 0
    assert job["burst"]["memory_notice"] == "absent"
    for free in (job["serial"], other["burst"]):  # no limit, so nothing to record
        assert "scope_memory_max_bytes" not in free


def test_a_notice_job_without_the_warning_fails(node: Path) -> None:
    assert start(node, noticing(warnings=[])) == 1
    assert failed(node) == ["burst-memory-notice"]


def test_the_warning_is_read_by_its_code_and_not_by_its_wording(node: Path) -> None:
    words = [{**GIVEN[0], "message": "Memory fit not proven: nothing like it"}]
    assert start(node, noticing(warnings=words)) == 0


def test_a_message_that_sounds_like_the_warning_is_not_the_warning(node: Path) -> None:
    other = [{"code": "something_else", "message": "Memory: this job may need about 1 GB"}]
    assert start(node, noticing(warnings=other)) == 1
    assert failed(node) == ["burst-memory-notice"]


@pytest.mark.parametrize("stated", [46284652544, 256 * MIB + 1, 0])
def test_a_notice_that_states_another_limit_fails(node: Path, stated: int) -> None:
    assert start(node, noticing(plan_limit=stated)) == 1
    assert failed(node) == ["burst-memory-limit"]
    assert results(node)["jobs"][0]["burst"]["plan_limit_bytes"] is None


def test_a_source_value_as_the_price_limit_fails_and_stays_out_of_the_report(node: Path) -> None:
    (node / "tier/patients.csv").write_text("ZIP\n90210\n")
    assert start(node, noticing(plan_limit=90210)) == 1
    assert failed(node) == ["burst-memory-limit"]
    assert "90210" not in (node / "work" / run.RESULTS).read_text()


def test_a_price_that_does_not_call_the_notice_due_fails(node: Path) -> None:
    assert start(node, noticing(plan_due=False)) == 1
    assert failed(node) == ["burst-memory-limit"]


@pytest.mark.parametrize("plan", [{"plan_garbage": True}, {"plan_rc": 2}])
def test_a_price_that_gives_no_document_fails(node: Path, plan: dict[str, Any]) -> None:
    assert start(node, noticing(**plan)) == 1
    assert failed(node) == ["burst-memory-limit"]


def test_a_silent_job_with_the_warning_fails(node: Path) -> None:
    assert start(node, silent(warnings=GIVEN)) == 1
    assert failed(node) == ["burst-memory-silent"]


MALFORMED = ["oops", None, [{"message": "no code"}], ["memory_may_not_fit"], GIVEN * 2]


@pytest.mark.parametrize("warnings", MALFORMED)
def test_a_malformed_warnings_field_fails_a_notice_job(node: Path, warnings: object) -> None:
    assert start(node, noticing(warnings=warnings)) == 1
    assert failed(node) == ["burst-memory-notice"]


@pytest.mark.parametrize("warnings", MALFORMED)
def test_a_malformed_warnings_field_fails_a_silent_job(node: Path, warnings: object) -> None:
    assert start(node, silent(warnings=warnings)) == 1
    assert failed(node) == ["burst-memory-silent"]


def test_a_result_without_any_warnings_field_is_malformed(node: Path) -> None:
    assert _memory.notice_state({"result": {}}) == "malformed"
    assert _memory.notice_state(None) == "malformed"
    assert _memory.notice_state({"result": {"warnings": []}}) == "absent"


@pytest.mark.parametrize(
    ("applied", "words"),
    [("1073741824", ["memory-scope"]), ("max", ["memory-scope", "memory-limit"])],
)
def test_a_scope_that_did_not_take_the_limit_fails(
    node: Path, applied: str, words: list[str]
) -> None:
    (node / "applies").write_text(applied)
    assert start(node, noticing()) == 1
    assert failed(node) == [f"burst-{word}" for word in words]


def test_a_limit_is_kept_in_whole_pages() -> None:
    scope = _memory.Scope((1 << 30) + 1, Path("/absent"))
    scope.max_bytes = 1 << 30
    assert scope.holds
    scope.max_bytes = 1 << 29
    assert not scope.holds


@pytest.mark.parametrize("dies", [int(signal.SIGKILL), 137])
def test_a_kill_under_the_limit_is_a_setup_fault(node: Path, dies: int) -> None:
    assert start(node, noticing(dies=dies)) == 1
    assert failed(node)[0] == "burst-exit"
    assert results(node)["jobs"][0]["burst"]["reason"] == "setup: memory limit too tight"


def test_another_end_under_the_limit_is_not_a_setup_fault(node: Path) -> None:
    assert start(node, noticing(dies=int(signal.SIGSEGV))) == 1
    assert results(node)["jobs"][0]["burst"]["reason"] == "signal"


def test_the_harness_timeout_is_not_taken_for_the_limit() -> None:
    ended = supervise.Supervised(("x",), -int(signal.SIGKILL), True, 1, 1, 0, "", "", None)
    assert not _memory.was_killed(ended)


@pytest.mark.parametrize("systemd", ["refuses", "ignores"])
def test_a_node_that_cannot_limit_a_job_is_refused(
    node: Path, systemd: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (node / systemd).touch()
    assert "memory limit" in refused(node, start(node, noticing()), capsys)


@pytest.mark.parametrize(
    ("row", "word"),
    [
        ({"args": ["--quiet"]}, "--quiet"),
        ({"args": ["--chunked"]}, "forced route"),
        ({"expect_route": "chunked"}, "sequential"),
        ({"tier": "s"}, "tier m or l"),
        ({"mode": "generate"}, "tier m or l"),
        ({"memory_limit_mib": 0}, "positive"),
        ({"memory_limit_mib": True}, "wrong type"),
        ({"memory_limit_peaks": 2}, "never both"),
        ({"memory_expect": None}, "memory_expect = notice or silent"),
        ({"memory_expect": "loud"}, "memory_expect = notice or silent"),
    ],
)
def test_a_memory_row_that_could_not_be_judged_is_refused(
    node: Path, row: dict[str, Any], word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert word in refused(node, start(node, {}, {**noticing(), **row}), capsys)


def test_a_limit_without_an_expectation_and_an_expectation_without_a_limit_are_refused(
    node: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = noticing()
    del bare["memory_expect"]
    assert "memory_expect" in refused(node, start(node, {}, bare), capsys)
    alone = {"expect_route": "sequential", "memory_expect": "silent"}
    assert "needs a memory limit" in refused(node, start(node, {}, alone), capsys)


def test_the_committed_table_has_one_job_of_each_kind() -> None:
    jobs = {job.id: job for job in _judge.load_jobs(run.ROOT / "docs/qa/prodsim/jobs.toml")}
    quiet, loud = jobs["mask-memory-m"], jobs["mask-memory-l"]
    assert (quiet.memory_expect, quiet.memory_limit_peaks, quiet.memory_limit_mib) == (
        "silent",
        2,
        0,
    )
    assert (loud.memory_expect, loud.memory_limit_peaks, loud.memory_limit_mib) == (
        "notice",
        0,
        256,
    )
    assert loud.memory_limit_bytes(10**9) == 256 * MIB
    assert quiet.memory_limit_bytes(10**9) == 2 * 10**9
