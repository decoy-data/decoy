"""How the CLI words an engine vault refusal: one table from the reason code to the hint.

`decoy unmask` and `decoy report vault` both open vaults and both refuse the same ways, so the
hints live here once. The text is the engine's own message, which names no path, key or value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def is_vault_code(code: object) -> bool:
    """True for a code in the engine's vault refusal registry (`vault_tampered`, ...).

    Membership, not a `vault_` prefix: the registry also holds codes such as `weak_mask_secret`,
    and a prefix match would claim any future `vault_*` code the engine does not refuse with.
    """
    from decoy_engine.vault import VAULT_REFUSAL_CODES

    return isinstance(code, str) and code in VAULT_REFUSAL_CODES


def vault_hint(code: str) -> SafeText | None:
    """The remedy for a vault refusal as typed text, or None when the engine text says enough."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    runtime = reasons.runtime
    if code == runtime.VAULT_TAMPERED:
        return cast(
            "SafeText",
            SafeText.const("the vault was changed or damaged after it was written; do not use it."),
        )
    if code == runtime.VAULT_PROTOCOL_VERSION_MISMATCH:
        return cast(
            "SafeText",
            SafeText.const(
                "the vault was written under a different engine protocol version; "
                "re-mask under the current engine, or use the engine version that wrote the vault."
            ),
        )
    if code == runtime.VAULT_KEY_MISMATCH:
        return cast(
            "SafeText",
            SafeText.const(
                "use the mask secret (--mask-secret or global_settings.mask_secret_ref) "
                "of the `decoy run --vault` call that wrote this vault."
            ),
        )
    if code == runtime.VAULT_FORMAT_UNSUPPORTED:
        return cast(
            "SafeText",
            SafeText.const("re-mask with `decoy run --vault` to write a vault this engine reads."),
        )
    return None


def vault_kept_text(exc: BaseException) -> SafeText:
    """A delivery refusal's typed text, then the fact that the vault was committed first."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import failure_text, message_of

    typed = message_of(exc)
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{text}; the vault holds this run's mappings.",
            texts={"text": typed if typed is not None else failure_text(exc)},
        ),
    )


def vault_failure_text(exc: BaseException) -> SafeText:
    """The text of an engine vault refusal. A missing vault package also names the extra to
    install: the engine's own wording is not shown, so the fix is written here."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import failure_text

    text = failure_text(exc)
    if getattr(exc, "code", None) != reasons.runtime.VAULT_CRYPTO_NOT_INSTALLED:
        return text
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{text} Install it with: pip install 'decoy-engine[vault]'", texts={"text": text}
        ),
    )
