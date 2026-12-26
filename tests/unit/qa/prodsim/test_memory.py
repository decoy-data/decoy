"""Prod-sim jobs whose burst run is under a memory limit of its own (`_memory.py`)."""

from __future__ import annotations

import signal
from pathlib import Path
from typing import Any

import pytest
from scripts.bench import supervise
from scripts.qa.prodsim import _memory, run
from tests.unit.qa.prodsim._stub import failed, refused, results, start

NOTICE = "Memory fit not proven: lower bound 0 bytes, budget 7 bytes, host limit {limit} bytes."


def limited(*notices: str, **plan: object) -> dict[str, Any]:
    route = {"execution_mode": "sequential"}
    row = {"expect_route": "sequential", "memory_limit_peaks": 2}
    return {**row, "plan": {"route": route, "notices": list(notices), **plan}}


@pytest.mark.serial  # it reads the measured memory peak of the stub
def test_a_limited_run_that_states_its_own_limit_passes(node: Path) -> None:
    assert start(node, limited("another line", NOTICE), {}) == 0
    job, other = results(node)["jobs"]
    limit = 2 * job["serial"]["peak_rss_bytes"]
    assert job["memory_limit_peaks"] == 2 and limit > 0
    assert job["burst"]["scope_memory_max_bytes"] == limit
    assert job["burst"]["notice_host_limit_bytes"] == limit
    for free in (job["serial"], other["burst"]):  # no limit, so nothing to record
        assert "scope_memory_max_bytes" not in free


def test_the_words_of_the_notice_may_change(node: Path) -> None:
    line = "Memory fit not proven: at least 0, planned 7, and the host has {limit}"
    assert start(node, limited(line)) == 0


@pytest.mark.parametrize(
    "notices",
    [
        [],
        [NOTICE, NOTICE],
        [f"note: {NOTICE}"],
        ["Memory fit not proven: budget 7 bytes, host limit {limit} bytes."],
        [f"{NOTICE} Row 3."],
    ],
)
def test_a_limited_run_without_one_readable_notice_fails(node: Path, notices: list[str]) -> None:
    assert start(node, limited(*notices)) == 1
    assert failed(node) == ["burst-memory-notice", "burst-memory-limit"]


def test_a_notice_with_another_limit_fails(node: Path) -> None:
    assert start(node, limited(NOTICE.format(limit=46284652544))) == 1
    assert failed(node) == ["burst-memory-limit"]
    assert results(node)["jobs"][0]["burst"]["notice_host_limit_bytes"] == 46284652544


@pytest.mark.parametrize(
    ("applied", "words"),
    [("1073741824", ["memory-scope"]), ("max", ["memory-scope", "memory-limit"])],
)
def test_a_scope_that_did_not_take_the_limit_fails(
    node: Path, applied: str, words: list[str]
) -> None:
    (node / "applies").write_text(applied)
    assert start(node, limited(NOTICE.format(limit=1073741824))) == 1
    assert failed(node) == [f"burst-{word}" for word in words]


def test_a_limit_is_kept_in_whole_pages() -> None:
    scope = _memory.Scope((1 << 30) + 1, Path("/absent"))
    scope.max_bytes = 1 << 30
    assert scope.holds
    scope.max_bytes = 1 << 29
    assert not scope.holds


@pytest.mark.parametrize(("stated", "word"), [("90210", "captures"), ("090210", "memory-notice")])
def test_a_source_value_in_the_notice_does_not_reach_the_record(
    node: Path, stated: str, word: str
) -> None:
    (node / "tier/patients.csv").write_text("ZIP\n90210\n")
    assert start(node, limited(NOTICE.format(limit=stated))) == 1
    assert f"burst-{word}" in failed(node)
    assert "90210" not in (node / "work" / run.RESULTS).read_text()


@pytest.mark.parametrize(
    "count", ["-4096", "+4096", "4,096", "4096.5", ".5", "04096", "9" * 5000, "4096 of 8192"]
)
def test_only_three_plain_counts_are_read(count: str) -> None:
    assert _memory.notice_host_limit(NOTICE.format(limit="4096") + "\n") == 4096
    assert _memory.notice_host_limit(NOTICE.format(limit=count) + "\n") is None


@pytest.mark.parametrize("dies", [int(signal.SIGKILL), 137])
def test_a_kill_under_the_limit_is_a_setup_fault(node: Path, dies: int) -> None:
    assert start(node, limited(NOTICE, dies=dies)) == 1
    assert failed(node)[0] == "burst-exit"
    assert results(node)["jobs"][0]["burst"]["reason"] == "setup: memory limit too tight"


def test_another_end_under_the_limit_is_not_a_setup_fault(node: Path) -> None:
    assert start(node, limited(NOTICE, dies=int(signal.SIGSEGV))) == 1
    assert results(node)["jobs"][0]["burst"]["reason"] == "signal"


def test_the_harness_timeout_is_not_taken_for_the_limit() -> None:
    ended = supervise.Supervised(("x",), -int(signal.SIGKILL), True, 1, 1, 0, "", "", None)
    assert not _memory.was_killed(ended)


@pytest.mark.parametrize("systemd", ["refuses", "ignores"])
def test_a_node_that_cannot_limit_a_job_is_refused(
    node: Path, systemd: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (node / systemd).touch()
    assert "memory limit" in refused(node, start(node, limited(NOTICE)), capsys)


@pytest.mark.parametrize(
    ("row", "word"),
    [
        ({"args": ["--quiet"]}, "--quiet"),
        ({"args": ["--chunked"]}, "forced route"),
        ({"expect_route": "chunked"}, "sequential"),
        ({"tier": "s"}, "tier m or l"),
        ({"mode": "generate"}, "tier m or l"),
        ({"memory_limit_peaks": 0}, "positive"),
        ({"memory_limit_peaks": True}, "wrong type"),
    ],
)
def test_a_row_that_could_not_show_the_notice_is_refused(
    node: Path, row: dict[str, Any], word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert word in refused(node, start(node, {}, {**limited(NOTICE), **row}), capsys)
