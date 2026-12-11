"""The result of one tester session and the one rule that turns it into an exit code (plan 10a.2).

A session ends in one of three ways: the agent finished (`ok`), it hit a subscription usage limit
(`paused`) or the run failed. The launcher builds a `SessionResult` only after the container is
gone and the inbox was taken in, so a result is also the proof that intake completed. A paused
session carries the delay until the usage limit resets, so the orchestrator reruns it as a new
session without reading the capture.

The usage-limit patterns are matched on the node-local capture only. A capture is data about the
run, so nothing here returns a piece of it: the one number read out is the reset time.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from scripts.qa import findings, textio
from scripts.qa.sandbox import SandboxError

OK, PAUSED, FAILED = "ok", "paused", "failed"
STATES = (OK, PAUSED, FAILED)
EXIT_OK, EXIT_FAILED, EXIT_PAUSED = 0, 1, 3  # 2 stays the launcher's "refused before it started"
FALLBACK_RETRY = 60 * 60  # a limit message with no reset time

# A fixed list. The first group, when present, is the reset time as epoch seconds.
USAGE_LIMIT_PATTERNS = (
    re.compile(rb"usage limit reached\|(\d{9,11})", re.IGNORECASE),
    re.compile(rb"usage limit reached", re.IGNORECASE),
    re.compile(
        rb"you(?:'|\xe2\x80\x99)ve hit your (?:session |weekly |usage )?limit", re.IGNORECASE
    ),
)


@dataclass(frozen=True)
class AgentExit:
    """How the agent run ended: a state and, when paused, the seconds until the reset."""

    state: str
    retry_after_seconds: int = 0


def classify(code: int, capture: bytes, now: float | None = None) -> AgentExit:
    """One agent exit: ok, a usage-limit pause with its delay, or a failure."""
    for pattern in USAGE_LIMIT_PATTERNS:
        found = pattern.search(capture)
        if found is None:
            continue
        if not found.groups():
            return AgentExit(PAUSED, FALLBACK_RETRY)
        wait = int(int(found.group(1)) - (time.time() if now is None else now))
        return AgentExit(PAUSED, max(wait, 0))  # the real delay: a weekly reset is days away
    return AgentExit(OK if code == 0 else FAILED)


@dataclass(frozen=True)
class SessionResult:
    """The outcome of one session: the agent's state and what intake did with the inbox."""

    state: str
    published: int
    refused: int
    ids: tuple[str, ...]  # the ids that were published, names only
    retry_after_seconds: int = 0

    def __post_init__(self) -> None:
        if self.state not in STATES or min(self.published, self.refused) < 0:
            raise SandboxError("a session result is not valid")
        if self.retry_after_seconds and self.state != PAUSED:
            raise SandboxError("only a paused session has a retry delay")

    def exit_code(self) -> int:
        return exit_code(self)

    def dumps(self) -> bytes:
        """The `result.toml` text: the state, the counts, the ids and the retry delay."""
        doc = {
            "state": self.state,
            "published": self.published,
            "refused": self.refused,
            "ids": ",".join(self.ids),
            "retry_after_seconds": self.retry_after_seconds,
        }
        return textio.render(doc, findings.SCHEMA_VERSION)


def exit_code(result: SessionResult) -> int:
    """The one mapping to the process exit code: 0 only when the agent finished and intake did."""
    return {OK: EXIT_OK, PAUSED: EXIT_PAUSED}.get(result.state, EXIT_FAILED)
