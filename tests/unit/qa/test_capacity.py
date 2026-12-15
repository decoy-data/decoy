"""AT-10 (capacity): the total, the Podman user limit and the node lock."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.qa.sandbox import SandboxError, capacity


@pytest.mark.parametrize(
    ("free", "concurrency", "total"),
    [(10, 2, 2), (10, 9, 4), (3, 9, 3), (1, 9, 1), (0, 9, 0), (-2, 9, 0)],
)
def test_capacity_is_the_smallest_of_the_cap_the_slots_and_the_subscription(
    free: int, concurrency: int, total: int
) -> None:
    assert capacity.capacity(free, concurrency, users=9).total == total


def test_a_node_offers_one_slot_per_podman_user() -> None:
    """The node lock lets one launch run per user, so two slots on one user would only queue."""
    assert capacity.PODMAN_USERS == 1
    assert capacity.capacity(10).total == 1
    assert capacity.capacity(10, 9, users=3).total == 3
    assert capacity.capacity(10, 9, users=0).total == 0


def test_a_second_launch_for_the_user_refuses_and_the_lock_frees_on_exit() -> None:
    with capacity.node_lock():
        with pytest.raises(SandboxError, match="another launch"):
            with capacity.node_lock():
                pytest.fail("must not enter")
    with capacity.node_lock():
        pass


def test_the_lock_does_not_depend_on_a_run_root(tmp_path: Path) -> None:
    """Two launches with different run roots still share one lock: it sits in the user's state."""
    assert capacity.NODE_LOCK_DIR != tmp_path
    with capacity.node_lock():
        with pytest.raises(SandboxError):
            with capacity.node_lock():
                pass
