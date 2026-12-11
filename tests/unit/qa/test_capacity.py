"""AT-10 (capacity): the total, the Mac limit, usage-limit pause, retries and the node lock."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.qa.sandbox import SandboxError, capacity


@pytest.mark.parametrize(
    ("free", "concurrency", "total", "mac"),
    [(10, 2, 2, 2), (10, 9, 4, 2), (3, 9, 3, 2), (1, 9, 1, 1), (0, 9, 0, 0), (-2, 9, 0, 0)],
)
def test_capacity_is_the_smallest_of_the_cap_the_slots_and_the_subscription(
    free: int, concurrency: int, total: int, mac: int
) -> None:
    got = capacity.capacity(free, concurrency)
    assert (got.total, got.mac, got.linux) == (total, mac, total - mac)


def test_the_default_subscription_concurrency_is_two() -> None:
    assert capacity.capacity(10).total == 2


def test_a_clean_exit_is_ok_and_another_nonzero_is_a_harness_failure() -> None:
    assert capacity.classify(0, b"all done") == capacity.Exit(capacity.OK)
    assert capacity.classify(3, b"crashed") == capacity.Exit(capacity.FAILED)


def test_a_usage_limit_with_a_reset_time_pauses_until_then() -> None:
    got = capacity.classify(1, b"Usage limit reached|1700003600", now=1700000000)
    assert got == capacity.Exit(capacity.PAUSED, 3600)


def test_a_usage_limit_without_a_reset_waits_an_hour_and_a_past_reset_waits_nothing() -> None:
    assert capacity.classify(1, b"usage limit reached") == capacity.Exit(capacity.PAUSED, 3600)
    assert capacity.classify(1, b"usage limit reached|1600000000", now=1700000000).wait == 0
    assert capacity.classify(1, b"usage limit reached|9999999999", now=1700000000).wait == 6 * 3600


def test_a_usage_limit_pauses_even_when_the_exit_was_zero() -> None:
    assert capacity.classify(0, b"you've hit your limit").state == capacity.PAUSED


def test_a_paused_attempt_is_retried_after_the_wait_up_to_six_times() -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def attempt(n: int) -> capacity.Exit:
        calls.append(n)
        return capacity.Exit(capacity.PAUSED, 120) if n < 2 else capacity.Exit(capacity.OK)

    assert capacity.with_retries(attempt, sleeps.append) == capacity.Exit(capacity.OK)
    assert calls == [0, 1, 2] and sleeps == [120, 120]


def test_a_tester_that_stays_paused_stops_after_six_retries_still_paused() -> None:
    calls: list[int] = []

    def attempt(n: int) -> capacity.Exit:
        calls.append(n)
        return capacity.Exit(capacity.PAUSED, 1)

    result = capacity.with_retries(attempt, lambda s: None)
    assert result.state == capacity.PAUSED and calls == list(range(7))


def test_a_failure_is_never_retried() -> None:
    calls: list[int] = []

    def attempt(n: int) -> capacity.Exit:
        calls.append(n)
        return capacity.Exit(capacity.FAILED)

    capacity.with_retries(attempt, lambda s: None)
    assert calls == [0]


def test_a_second_pass_on_the_node_refuses_and_the_lock_frees_on_exit(tmp_path: Path) -> None:
    with capacity.node_lock(tmp_path):
        with pytest.raises(SandboxError, match="another pass"):
            with capacity.node_lock(tmp_path):
                pytest.fail("must not enter")
    with capacity.node_lock(tmp_path):
        pass
