"""Where a delivery passes the first write that cannot be undone, and the vault that goes first."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from decoy.cli.io._layout_errors import LayoutWarning
from decoy.ui import stop_signals


_KEPT = LayoutWarning(
    "delivery.vault_kept",
    "some outputs of this run may be in place, so its vault was kept: it reverses them. Give the "
    "next run another --vault path, or remove those files and the vault first.",
)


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
        self._pending: tuple[Callable[[], None], Path] | None = None
        self._made: Path | None = None  # the vault this run created and may take back
        self.in_place = False  # whether a table written one by one may be in place

    def watch(self, writer: object) -> None:
        self.probe = _VaultProbe(writer)

    def hold_vault(self, commit: Callable[[], None], vault: Path) -> None:
        """A vault the sink publishes itself: it waits for `cross`, so a run that is stopped,
        refused or withheld leaves no vault that would block the next one."""
        self._pending = commit, vault

    def cross(self) -> None:
        """Hold a stop from here on, then publish the waiting vault, before any table."""
        stop_signals.finish_command()
        pending, self._pending = self._pending, None
        if pending is not None:
            commit, vault = pending
            commit()  # refuses a vault that is already there, so this one is the run's own
            self._made, self.fact = vault, "committed"

    def take_back(self, *, in_place: bool) -> LayoutWarning | None:
        """After a failed publication: remove the vault this run wrote, so it does not refuse the
        next one, only when it is certain that no output of the run is in place. Otherwise it
        stays, since it is what reverses those files, and the warning to show is returned. A
        vault that was there before is never one of these."""
        made, self._made = self._made, None
        if made is None:
            return None
        if in_place:
            return _KEPT
        with contextlib.suppress(OSError):
            made.unlink()
            self.fact = "not_used"
        return None
