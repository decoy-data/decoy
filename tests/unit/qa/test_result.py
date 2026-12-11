"""AT-10 (result contract): one `SessionResult`, one exit-code rule, usage-limit classification."""

from __future__ import annotations

import pytest
from scripts.qa.sandbox import SandboxError, result


@pytest.mark.parametrize(
    ("state", "code"),
    [(result.OK, 0), (result.PAUSED, result.EXIT_PAUSED), (result.FAILED, result.EXIT_FAILED)],
)
def test_only_an_ok_result_exits_zero(state: str, code: int) -> None:
    retry = 30 if state == result.PAUSED else 0
    assert result.SessionResult(state, 1, 0, ("p1-aaaaaa",), retry).exit_code() == code
    assert (code == 0) == (state == result.OK)


def test_a_result_with_an_unknown_state_or_a_stray_retry_delay_is_refused() -> None:
    with pytest.raises(SandboxError):
        result.SessionResult("done", 0, 0, ())
    with pytest.raises(SandboxError):
        result.SessionResult(result.OK, 0, 0, (), 5)


def test_the_result_file_holds_the_counts_ids_and_delay() -> None:
    text = result.SessionResult(result.PAUSED, 2, 1, ("a-b", "c-d"), 90).dumps().decode()
    assert 'state = "paused"' in text and "published = 2" in text and "refused = 1" in text
    assert 'ids = "a-b,c-d"' in text and "retry_after_seconds = 90" in text


def test_a_clean_exit_is_ok_and_another_nonzero_is_a_failure() -> None:
    assert result.classify(0, b"all done") == result.AgentExit(result.OK)
    assert result.classify(3, b"crashed") == result.AgentExit(result.FAILED)


def test_a_usage_limit_with_a_reset_time_pauses_until_then() -> None:
    got = result.classify(1, b"Usage limit reached|1700003600", now=1700000000)
    assert got == result.AgentExit(result.PAUSED, 3600)


def test_a_limit_without_a_reset_uses_the_fixed_delay_and_a_past_reset_is_zero() -> None:
    assert result.classify(1, b"usage limit reached").retry_after_seconds == result.FALLBACK_RETRY
    old = result.classify(1, b"usage limit reached|1600000000", now=1700000000)
    assert old.retry_after_seconds == 0


def test_a_reset_a_day_away_is_reported_in_full() -> None:
    day = 24 * 60 * 60
    got = result.classify(1, f"usage limit reached|{1700000000 + day}".encode(), now=1700000000)
    assert got == result.AgentExit(result.PAUSED, day)


def test_a_usage_limit_pauses_even_when_the_exit_was_zero() -> None:
    assert result.classify(0, b"you've hit your limit").state == result.PAUSED
