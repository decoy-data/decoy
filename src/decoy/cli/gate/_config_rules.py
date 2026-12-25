"""Config-layer refusals the engine schema does not make. Each reads the config alone."""

from __future__ import annotations

from typing import Any

from decoy._display import Loc
from decoy._safe_messages import text_of
from decoy.cli.gate._layers import GateFinding


def secret_ref_findings(raw: dict[str, Any]) -> list[GateFinding]:
    """The refusal for a malformed `mask_secret_ref`, by the shape rule `decoy run` applies.
    The secret is not read, and the text holds no part of the reference."""
    from decoy_engine.reasons import runtime

    from decoy import _mask_secret

    settings = raw.get("global_settings")
    ref = settings.get("mask_secret_ref") if isinstance(settings, dict) else None
    problem = None if ref is None else _mask_secret.mask_secret_ref_problem(ref)
    if problem is None:
        return []
    unknown = problem == _mask_secret.UNKNOWN_PROVIDER
    return [
        GateFinding(
            "config",
            "error",
            str(runtime.SECRET_PROVIDER_UNKNOWN if unknown else runtime.BAD_SECRET_REF),
            text_of(_mask_secret.MaskSecretFlagError(problem)),
            Loc.of("global_settings", "mask_secret_ref"),
        )
    ]
