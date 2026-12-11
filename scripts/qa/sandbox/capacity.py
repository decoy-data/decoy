"""Tester capacity and subscription usage limits (plan 5.8).

Capacity is one total across nodes, `min(4, free worker slots, subscription concurrency)`, and the
Mac takes at most two of it because the Apple licence allows two guests at once. A tester that ends
on a recognized usage-limit message is paused, never reported as a product finding: the launcher
keeps its safe artifacts, waits for the reset and tries again in a fresh sandbox.

The usage-limit patterns are matched on the node-local capture only. A capture is data about the
run, so nothing here returns a piece of it: the one number read out is the reset time.
"""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import io
from scripts.qa.sandbox import SandboxError

TOTAL_CAP = 4  # leaves 2 builder slots for remediation
MAC_CAP = 2  # Apple's licence: two macOS guests at once
SUBSCRIPTION_CONCURRENCY = 2  # one constant; raise it when the subscription allows more
MAX_RETRIES = 6
DEFAULT_WAIT = 60 * 60
MAX_WAIT = 6 * 60 * 60

# A fixed list. The first group, when present, is the reset time as epoch seconds.
USAGE_LIMIT_PATTERNS = (
    re.compile(rb"usage limit reached\|(\d{9,11})", re.IGNORECASE),
    re.compile(rb"usage limit reached", re.IGNORECASE),
    re.compile(
        rb"you(?:'|\xe2\x80\x99)ve hit your (?:session |weekly |usage )?limit", re.IGNORECASE
    ),
)

OK, PAUSED, FAILED = "ok", "paused", "failed"


@dataclass(frozen=True)
class Capacity:
    total: int
    mac: int

    @property
    def linux(self) -> int:
        return self.total - self.mac


def capacity(free_slots: int, concurrency: int = SUBSCRIPTION_CONCURRENCY) -> Capacity:
    total = max(0, min(TOTAL_CAP, free_slots, concurrency))
    return Capacity(total, min(MAC_CAP, total))


@dataclass(frozen=True)
class Exit:
    state: str  # ok, paused or failed
    wait: int = 0  # seconds until the reset when paused


def classify(code: int, capture: bytes, now: float | None = None) -> Exit:
    """One tester exit: ok, a usage-limit pause with its wait, or a harness failure."""
    for pattern in USAGE_LIMIT_PATTERNS:
        found = pattern.search(capture)
        if found is None:
            continue
        reset = int(found.group(1)) if found.groups() else None
        if reset is None:
            return Exit(PAUSED, DEFAULT_WAIT)
        wait = int(reset - (time.time() if now is None else now))
        return Exit(PAUSED, min(max(wait, 0), MAX_WAIT))
    return Exit(OK if code == 0 else FAILED)


def with_retries(
    attempt: Callable[[int], Exit],
    sleep: Callable[[float], None] = time.sleep,
) -> Exit:
    """Run `attempt(n)` and, while it pauses on a usage limit, wait and run it again.

    Stops after `MAX_RETRIES` retries and returns the last exit, still paused, so the caller
    records it. Each attempt starts a fresh sandbox, so nothing carries over between tries.
    """
    result = attempt(0)
    for n in range(1, MAX_RETRIES + 1):
        if result.state != PAUSED:
            break
        sleep(result.wait)
        result = attempt(n)
    return result


@contextlib.contextmanager
def node_lock(run_root: Path) -> Iterator[None]:
    """The node-wide pass lock: a second pass on this node refuses to start.

    The kernel drops it when the launcher dies, so a killed pass never blocks the next one, and
    token removal and label cleanup run while it is held.
    """
    claim = io.exclusive_claim(Path(run_root) / "node", wait=False)
    try:
        claim.__enter__()
    except BlockingIOError:
        raise SandboxError("another pass is running on this node") from None
    try:
        yield
    finally:
        claim.__exit__(None, None, None)
