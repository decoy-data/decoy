"""One fixed remedy text per surface for the engine's keyed-secret refusal.

The engine refuses a keyed strategy with no admitted mask secret
(`keyed_strategy_requires_secret`) and words the fix for its own Python API
(`run(key_provider=...)`). A CLI or `decoy.mask()` user cannot act on that, so each surface
replaces it with fixed text naming its own remedy. Fixed text keeps the message closed-set:
nothing from the pipeline, the environment or the exception can ride along.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from decoy._safe_slots import token_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

CODE = "keyed_strategy_requires_secret"

_FORMS = "an env:NAME or file:/PATH reference to a secret of at least 32 bytes (hex or base64)"
_EXPORT = "export DECOY_MASK_SECRET=$(openssl rand -hex 32)"
_LOCAL = f"For local development: {_EXPORT}"

RUN = (
    f"{CODE}: this pipeline uses a keyed masking strategy and no mask secret was supplied. "
    f"Pass --mask-secret with {_FORMS}, or set global_settings.mask_secret_ref in the "
    f"pipeline YAML (one place, not both). {_LOCAL}, then add "
    "--mask-secret env:DECOY_MASK_SECRET. See `decoy explain keys`."
)

UNMASK = (
    f"{CODE}: reversing keyed columns needs the mask secret the run used. Pass "
    f"--mask-secret with {_FORMS}, or set global_settings.mask_secret_ref in the pipeline "
    "YAML (one place, not both): the same secret the mask run used. See `decoy explain keys`."
)

REPORT_VAULT = (
    f"{CODE}: a vault is encrypted under the mask secret the run used, and none was "
    f"supplied. Pass --mask-secret with {_FORMS}, or set global_settings.mask_secret_ref in "
    "the pipeline YAML (one place, not both): the same secret the `decoy run --vault` call "
    "used. See `decoy explain keys`."
)

TOKENIZE = (
    f"{CODE}: tokenize is keyed and no mask secret was supplied. Pass --mask-secret with "
    f"{_FORMS}, or set global_settings.mask_secret_ref in the pipeline YAML (one place, not "
    f"both). {_LOCAL}, then add --mask-secret env:DECOY_MASK_SECRET. See `decoy explain keys`."
)

API = (
    f"{CODE}: this pipeline uses a keyed masking strategy and no mask secret was supplied. "
    f"Pass mask_secret= with {_FORMS}, or set global_settings.mask_secret_ref in the "
    "config (one place, not both). See `decoy explain keys`."
)

INIT_HINT = (
    "this pipeline uses keyed strategies, so `decoy run` needs a mask secret: "
    "--mask-secret env:DECOY_MASK_SECRET (or file:/PATH), or "
    "global_settings.mask_secret_ref. See `decoy explain keys`."
)

# The comment block a keyed scaffold or bundled template carries.
YAML_COMMENT = (
    "# Keyed: a mask secret is REQUIRED. Without one `decoy run` refuses with\n"
    f"# {CODE} (there is no seed fallback). Supply a >=32-byte secret:\n"
    "#   export DECOY_MASK_SECRET=$(openssl rand -hex 32)\n"
    "#   decoy run pipeline.yaml --mask-secret env:DECOY_MASK_SECRET\n"
    '# or set global_settings.mask_secret_ref: "env:DECOY_MASK_SECRET" (or "file:/PATH").\n'
    "# See `decoy explain keys`.\n"
)

# The same block for a `.decoy` scaffold: the secret is a `secret` line of the pipeline.
DECOY_COMMENT = (
    "# Keyed: a mask secret is REQUIRED. Without one `decoy run` refuses with\n"
    f"# {CODE} (there is no seed fallback). Supply a >=32-byte secret:\n"
    "#   export DECOY_MASK_SECRET=$(openssl rand -hex 32)\n"
    "#   decoy run pipeline.decoy --mask-secret env:DECOY_MASK_SECRET\n"
    '# or add `secret ref("env:DECOY_MASK_SECRET")` (or "file:/PATH") inside the pipeline block.\n'
    "# See `decoy explain keys`.\n"
)

# The comment block of the bundled example that declares the reference. On the current engine pin
# its faker rules draw from the seed, but its `hash` column is keyed and a declared reference is
# always read first, so the run needs the variable set.
YAML_COMMENT_DECLARED = (
    "# This file reads its mask secret from the DECOY_MASK_SECRET variable. With the variable\n"
    "# unset `decoy run` stops before it reads any data. Make a >=32-byte secret once:\n"
    "#   export DECOY_MASK_SECRET=$(openssl rand -hex 32)\n"
    '# or point global_settings.mask_secret_ref at "file:/PATH". See `decoy explain keys`.\n'
)

# Every other secret refusal: fixed text by registered code. The engine's own message is never
# printed, so nothing a provider, a ref or a path put in it can reach the terminal or --json.
SECRET_REMEDIES = {
    "weak_mask_secret": (
        "weak_mask_secret: the mask secret is shorter than 32 bytes. Use a secret of at least "
        f"32 bytes (hex or base64). {_LOCAL}. See `decoy explain keys`."
    ),
    "missing_mask_secret": (
        "missing_mask_secret: the referenced mask secret is not set (an unset env: variable or "
        "a missing or empty file: path). Check the reference. To reverse or read earlier "
        "output, set the same secret the mask run used: a new secret cannot read it. "
        f"For a new key only: {_EXPORT}. "
        "See `decoy explain keys`."
    ),
    "bad_secret_ref": (
        f"bad_secret_ref: the mask secret reference is malformed; use {_FORMS}. "
        "See `decoy explain keys`."
    ),
    "secret_provider_unknown": (
        "secret_provider_unknown: the reference names a secret provider this CLI does not "
        "register (it reads env: and file: references). See `decoy explain keys`."
    ),
    "secret_file_permissions_unsafe": (
        "secret_file_permissions_unsafe: the mask secret file must be owner-only (no group or "
        "other access): chmod 600 it, or make it with umask 077. See `decoy explain keys`."
    ),
}


_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def _forms() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "an env:NAME or file:/PATH reference to a secret of at least 32 bytes (hex or base64)"
        ),
    )


def _local() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("For local development: export DECOY_MASK_SECRET=$(openssl rand -hex 32)"),
    )


def _keyed_remedy(keyed_remedy: str) -> SafeText | None:
    """The typed form of one surface's remedy (`RUN`, `UNMASK`, `REPORT_VAULT`, `TOKENIZE`), or
    `None` for any other text."""
    from decoy_engine.safe_output import SafeText

    forms, local = _forms(), _local()
    if keyed_remedy == RUN:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "keyed_strategy_requires_secret: this pipeline uses a keyed masking strategy "
                "and no mask secret was supplied. Pass --mask-secret with {forms}, or set "
                "global_settings.mask_secret_ref in the pipeline YAML (one place, not both). "
                "{local}, then add --mask-secret env:DECOY_MASK_SECRET. "
                "See `decoy explain keys`.",
                texts={"forms": forms, "local": local},
            ),
        )
    if keyed_remedy == UNMASK:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "keyed_strategy_requires_secret: reversing keyed columns needs the mask secret "
                "the run used. Pass --mask-secret with {forms}, or set "
                "global_settings.mask_secret_ref in the pipeline YAML (one place, not both): "
                "the same secret the mask run used. See `decoy explain keys`.",
                texts={"forms": forms},
            ),
        )
    if keyed_remedy == REPORT_VAULT:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "keyed_strategy_requires_secret: a vault is encrypted under the mask secret "
                "the run used, and none was supplied. Pass --mask-secret with {forms}, or set "
                "global_settings.mask_secret_ref in the pipeline YAML (one place, not both): "
                "the same secret the `decoy run --vault` call used. See `decoy explain keys`.",
                texts={"forms": forms},
            ),
        )
    if keyed_remedy == TOKENIZE:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "keyed_strategy_requires_secret: tokenize is keyed and no mask secret was "
                "supplied. Pass --mask-secret with {forms}, or set "
                "global_settings.mask_secret_ref in the pipeline YAML (one place, not both). "
                "{local}, then add --mask-secret env:DECOY_MASK_SECRET. "
                "See `decoy explain keys`.",
                texts={"forms": forms, "local": local},
            ),
        )
    return None


def _code_remedy(code: str) -> SafeText | None:
    """The typed form of `SECRET_REMEDIES[code]`, or `None` for a code that table does not hold."""
    from decoy_engine.safe_output import SafeText

    if code == "weak_mask_secret":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "weak_mask_secret: the mask secret is shorter than 32 bytes. Use a secret of "
                "at least 32 bytes (hex or base64). {local}. See `decoy explain keys`.",
                texts={"local": _local()},
            ),
        )
    if code == "missing_mask_secret":
        return cast(
            "SafeText",
            SafeText.const(
                "missing_mask_secret: the referenced mask secret is not set (an unset env: "
                "variable or a missing or empty file: path). Check the reference. To reverse "
                "or read earlier output, set the same secret the mask run used: a new secret "
                "cannot read it. For a new key only: export DECOY_MASK_SECRET=$(openssl rand "
                "-hex 32). See `decoy explain keys`."
            ),
        )
    if code == "bad_secret_ref":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "bad_secret_ref: the mask secret reference is malformed; use {forms}. "
                "See `decoy explain keys`.",
                texts={"forms": _forms()},
            ),
        )
    if code == "secret_provider_unknown":
        return cast(
            "SafeText",
            SafeText.const(
                "secret_provider_unknown: the reference names a secret provider this CLI does "
                "not register (it reads env: and file: references). See `decoy explain keys`."
            ),
        )
    if code == "secret_file_permissions_unsafe":
        return cast(
            "SafeText",
            SafeText.const(
                "secret_file_permissions_unsafe: the mask secret file must be owner-only (no "
                "group or other access): chmod 600 it, or make it with umask 077. "
                "See `decoy explain keys`."
            ),
        )
    return None


def secret_error_text(exc: BaseException, keyed_remedy: str) -> SafeText:
    """The typed fixed text for a `MaskSecretError`, chosen by its registered code; never
    `str(exc)`. An unregistered code, or a keyed remedy this module does not know, gets one
    fixed message led by the code when it has a code's shape (else `mask_secret_error`), and
    holding nothing else from the error."""
    from decoy_engine.safe_output import SafeText

    code = getattr(exc, "code", None)
    # Registered codes are a `str` subclass; take the plain value, and only a code shape.
    plain = str.__str__(code) if isinstance(code, str) else ""
    if not plain or not set(plain) <= _CODE_CHARS or len(plain) > 64:
        plain = "mask_secret_error"
    found = _keyed_remedy(keyed_remedy) if plain == CODE else _code_remedy(plain)
    if found is not None:
        return found
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{code}: the mask secret could not be admitted. See `decoy explain keys`.",
            names={"code": token_slot(plain)},
        ),
    )


def is_keyed_secret_refusal(exc: BaseException) -> bool:
    """The engine's keyed-secret refusal, matched by its registered code."""
    from decoy_engine.keyprovider import MaskSecretError

    return isinstance(exc, MaskSecretError) and getattr(exc, "code", None) == CODE


def config_is_keyed(config: dict) -> bool:
    """The engine's own pre-read classifier: does this config need a mask secret?"""
    from decoy_engine.secret_providers import secret_requirements_for_config

    return bool(secret_requirements_for_config(config))
