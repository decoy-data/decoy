"""What this run's own vault write did, as the writer recorded it."""

from __future__ import annotations

from typing import Literal


class VaultProbe:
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
