"""Where a delivery passes the first write that cannot be undone, and the vault that goes first."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from decoy.ui import stop_signals


class _VaultProbe:
    """Records what the vault writer's one publish did, by wrapping that call.

    The receipt does not say whether rule V ran and the file system cannot say whose file it
    is, so the sink keeps the writer's own outcome. Only `publish` is wrapped.
    """

    def __init__(self, writer: object) -> None:
        self.writer = writer
        self.outcome: Literal["pending", "published", "raised"] = "pending"
        self.exists = False  # the publish found a vault there (the engine then adopts or refuses)
        real = writer.publish  # type: ignore[attr-defined]

        def publish(out: object) -> object:
            from decoy_engine import reasons

            done = False
            try:
                result = real(out)
                done = True
                return result
            except Exception as exc:
                self.exists = getattr(exc, "code", None) == reasons.runtime.VAULT_EXISTS
                raise
            finally:
                self.outcome = "published" if done else "raised"

        writer.publish = publish  # type: ignore[attr-defined]


class CommitPoint:
    """One per delivery sink. Staging before it can be interrupted and leaves nothing behind.
    From it on a first stop is only recorded, so the delivery finishes and is reported."""

    def __init__(self) -> None:
        self.probe: _VaultProbe | None = None  # the vault the engine's stage publishes
        self.fact: Literal["not_used", "committed", "failed"] = "not_used"
        self._pending: Callable[[], None] | None = None

    def watch(self, writer: object) -> None:
        self.probe = _VaultProbe(writer)

    def hold_vault(self, commit: Callable[[], None]) -> None:
        """A vault the sink publishes itself: it waits for `cross`, so a run stopped or refused
        while it stages its tables leaves no vault that would block the next one."""
        self._pending = commit

    @property
    def owed(self) -> bool:
        """Whether a vault still waits to be written."""
        return self._pending is not None

    def cross(self) -> None:
        """Hold a stop from here on, then publish the waiting vault, before any table."""
        stop_signals.finish_command()
        commit, self._pending = self._pending, None
        if commit is not None:
            commit()
            self.fact = "committed"
