"""Tester capacity and the node lock (plan 5.8).

Capacity is one total across Linux nodes, `min(4, free worker slots, subscription concurrency,
Podman users)`. Each rootless Podman user runs one launch at a time (the node lock), so a node
never offers more slots than it has users.
The node lock is one private lock per rootless Podman user, kept under the user's own state
folder and never under a run root: the startup sweep removes every labelled container of that
user, so two launches with different run roots must still exclude each other.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import io
from scripts.qa.sandbox import SandboxError

TOTAL_CAP = 4  # leaves 2 builder slots for remediation
SUBSCRIPTION_CONCURRENCY = 2  # one constant; raise it when the subscription allows more
PODMAN_USERS = 1  # rootless Podman users set up for the testers on the node; one lock each
NODE_LOCK_DIR = Path("~/.local/state/decoy-qa").expanduser()


@dataclass(frozen=True)
class Capacity:
    total: int


def capacity(
    free_slots: int,
    concurrency: int = SUBSCRIPTION_CONCURRENCY,
    users: int = PODMAN_USERS,
) -> Capacity:
    return Capacity(max(0, min(TOTAL_CAP, free_slots, concurrency, users)))


@contextlib.contextmanager
def node_lock(directory: Path | None = None) -> Iterator[None]:
    """The per-user node lock: a second launch for this user refuses to start.

    The kernel drops it when the launcher dies, so a killed launch never blocks the next one. It
    is held from before the sweep until the session result is written.
    """
    claim = io.exclusive_claim((directory or NODE_LOCK_DIR) / "node", wait=False)
    try:
        claim.__enter__()
    except BlockingIOError:
        raise SandboxError("another launch is running for this user") from None
    try:
        yield
    finally:
        claim.__exit__(None, None, None)
