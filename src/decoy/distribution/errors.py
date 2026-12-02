"""Acyclic leaf for the install refusal shared by `installer`, `trust_state` and the key
rotation code. It imports nothing from this package, so the modules that raise it can import
each other without a cycle. `installer` re-exports `InstallError` for existing callers."""

from __future__ import annotations

from enum import Enum


class InstallError(RuntimeError):
    """A hard refusal: a failed verification or a broken bundle. The managed runtime is
    left exactly as it was (or rolled back)."""


class TrustCode(str, Enum):
    """The closed registry of the runtime reason codes of the update channel's trust decisions.
    `TrustRefusal`, the local rollback and the CLI output take their codes from here, so no
    caller repeats a string literal."""

    SIGNATURE_INVALID = "upgrade_signature_invalid"
    KEY_REVOKED = "upgrade_key_revoked"
    ROTATION_INVALID = "upgrade_rotation_invalid"
    ROTATION_REPLAYED = "upgrade_rotation_replayed"
    ROTATION_UNAVAILABLE = "upgrade_rotation_unavailable"
    FORMAT_UNKNOWN = "upgrade_format_unknown"
    ROLLBACK_KEY_ROTATED = "upgrade_rollback_key_rotated"
