"""One fixed remedy text per surface for the engine's keyed-secret refusal.

The engine refuses a keyed strategy with no admitted mask secret
(`keyed_strategy_requires_secret`) and words the fix for its own Python API
(`run(key_provider=...)`). A CLI or `decoy.mask()` user cannot act on that, so each surface
replaces it with fixed text naming its own remedy. Fixed text keeps the message closed-set:
nothing from the pipeline, the environment or the exception can ride along.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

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
    "this pipeline uses keyed strategies and declares global_settings.mask_secret_ref, so "
    "`decoy run` needs the variable it names (DECOY_MASK_SECRET) set to a >=32-byte secret. "
    "See `decoy explain keys`."
)

SECRET_REF = "env:DECOY_MASK_SECRET"
_RUN_OPTIONS = "--no-native"
_PLAIN_FILE = re.compile(r"[A-Za-z0-9._/][A-Za-z0-9._/-]*")
FILE_PLACEHOLDER = "<your-file>"


def file_ref(name: str) -> str:
    """The file name as a printed command may carry it, or the fixed placeholder.

    One allowlist for every command that names a scaffold file: letters, digits, `.`, `_`, `/`
    and `-` (not first). Anything else (a space, a leading dash, a nonbreaking space, a control
    character) prints `<your-file>`, so no shell quoting or header check has to guess.
    """
    return name if _PLAIN_FILE.fullmatch(name) else FILE_PLACEHOLDER


def validate_command(filename: str) -> str:
    """The one `decoy validate config` line for a scaffold file."""
    return f"decoy validate config {file_ref(filename)}"


def run_command(filename: str) -> str:
    """The one copyable run line for a scaffold file.

    `--no-native` is there for a source install with no companion, where a default run refuses
    before it reads a row; a managed install can drop it. A keyed file declares its secret
    reference, so the line passes no `--mask-secret` (the CLI refuses the flag and a declared
    reference together).
    """
    return f"decoy run {file_ref(filename)} {_RUN_OPTIONS}"


def _keyed_comment(filename: str, declare: str) -> str:
    return (
        "# Keyed: a mask secret is REQUIRED. This file reads it from the DECOY_MASK_SECRET\n"
        "# variable. With the variable unset `decoy run` refuses with missing_mask_secret before\n"
        f"# it reads any data; with no reference at all it refuses with {CODE}\n"
        "# (there is no seed fallback). Make a >=32-byte secret once:\n"
        "#   export DECOY_MASK_SECRET=$(openssl rand -hex 32)\n"
        f"#   {run_command(filename)}\n"
        f"# To read a file instead, {declare}\n"
        "# `--mask-secret` and a declared reference are refused together: remove the reference\n"
        "# first to pass the flag. See `decoy explain keys`.\n"
    )


def yaml_comment(filename: str) -> str:
    """The comment block a keyed YAML scaffold carries, with its run line for `filename`."""
    return _keyed_comment(filename, 'point global_settings.mask_secret_ref at "file:/PATH".')


def decoy_comment(filename: str) -> str:
    """The same block for a `.decoy` scaffold: the secret is a `secret` line of the pipeline."""
    return _keyed_comment(
        filename, 'change the `secret ref("env:DECOY_MASK_SECRET")` line to "file:/PATH".'
    )


# The default-name blocks. A bundled `.decoy` template carries `DECOY_COMMENT` byte for byte.
YAML_COMMENT = yaml_comment("pipeline.yaml")
DECOY_COMMENT = decoy_comment("pipeline.decoy")


def preset_with_filename(body: str, kind: str, filename: str) -> str:
    """A bundled preset text with its header run line naming `filename` instead of the default.

    Only the one known default line (`pipeline.<kind>`) is replaced, so the secret setup, the rest
    of the header and the preset body stay as they are. An unkeyed preset has no such line and is
    returned unchanged.
    """
    known = f"#   {run_command(f'pipeline.{kind}')}\n"
    return body.replace(known, f"#   {run_command(filename)}\n", 1)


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
# One table, typed: `SECRET_REMEDIES` (the plain text, for the API and the tests) is derived from it.
_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")

if TYPE_CHECKING:
    SECRET_REMEDIES: dict[str, str]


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


def _code_builders() -> dict[str, Callable[[], Any]]:
    """Code -> builder of its typed remedy. The one place these codes and texts are written."""
    from decoy_engine.safe_output import SafeText

    return {
        "weak_mask_secret": lambda: SafeText.literal_template(
            "weak_mask_secret: the mask secret is shorter than 32 bytes. Use a secret of "
            "at least 32 bytes (hex or base64). {local}. See `decoy explain keys`.",
            texts={"local": _local()},
        ),
        "missing_mask_secret": lambda: SafeText.const(
            "missing_mask_secret: the referenced mask secret is not set (an unset env: "
            "variable or a missing or empty file: path). Check the reference. To reverse "
            "or read earlier output, set the same secret the mask run used: a new secret "
            "cannot read it. For a new key only: export DECOY_MASK_SECRET=$(openssl rand "
            "-hex 32). See `decoy explain keys`."
        ),
        "bad_secret_ref": lambda: SafeText.literal_template(
            "bad_secret_ref: the mask secret reference is malformed; use {forms}. "
            "See `decoy explain keys`.",
            texts={"forms": _forms()},
        ),
        "secret_provider_unknown": lambda: SafeText.const(
            "secret_provider_unknown: the reference names a secret provider this CLI does "
            "not register (it reads env: and file: references). See `decoy explain keys`."
        ),
        "secret_file_permissions_unsafe": lambda: SafeText.const(
            "secret_file_permissions_unsafe: the mask secret file must be owner-only (no "
            "group or other access): chmod 600 it, or make it with umask 077. "
            "See `decoy explain keys`."
        ),
    }


def _keyed_builders() -> dict[str, Callable[[], Any]]:
    """Surface remedy (`RUN`, `UNMASK`, `REPORT_VAULT`, `TOKENIZE`) -> builder of its typed form."""
    from decoy_engine.safe_output import SafeText

    return {
        RUN: lambda: SafeText.literal_template(
            "keyed_strategy_requires_secret: this pipeline uses a keyed masking strategy "
            "and no mask secret was supplied. Pass --mask-secret with {forms}, or set "
            "global_settings.mask_secret_ref in the pipeline YAML (one place, not both). "
            "{local}, then add --mask-secret env:DECOY_MASK_SECRET. "
            "See `decoy explain keys`.",
            texts={"forms": _forms(), "local": _local()},
        ),
        UNMASK: lambda: SafeText.literal_template(
            "keyed_strategy_requires_secret: reversing keyed columns needs the mask secret "
            "the run used. Pass --mask-secret with {forms}, or set "
            "global_settings.mask_secret_ref in the pipeline YAML (one place, not both): "
            "the same secret the mask run used. See `decoy explain keys`.",
            texts={"forms": _forms()},
        ),
        REPORT_VAULT: lambda: SafeText.literal_template(
            "keyed_strategy_requires_secret: a vault is encrypted under the mask secret "
            "the run used, and none was supplied. Pass --mask-secret with {forms}, or set "
            "global_settings.mask_secret_ref in the pipeline YAML (one place, not both): "
            "the same secret the `decoy run --vault` call used. See `decoy explain keys`.",
            texts={"forms": _forms()},
        ),
        TOKENIZE: lambda: SafeText.literal_template(
            "keyed_strategy_requires_secret: tokenize is keyed and no mask secret was "
            "supplied. Pass --mask-secret with {forms}, or set "
            "global_settings.mask_secret_ref in the pipeline YAML (one place, not both). "
            "{local}, then add --mask-secret env:DECOY_MASK_SECRET. "
            "See `decoy explain keys`.",
            texts={"forms": _forms(), "local": _local()},
        ),
    }


def keyed_remedy_text(keyed_remedy: str) -> SafeText:
    """The typed text of a keyed-secret remedy (`RUN`, `UNMASK`, `REPORT_VAULT`, `TOKENIZE`),
    for a command that refuses before any engine error exists."""
    return cast("SafeText", _keyed_builders()[keyed_remedy]())


def __getattr__(name: str) -> object:
    """`SECRET_REMEDIES`: the plain text of each coded remedy, built on first use."""
    if name == "SECRET_REMEDIES":
        table = {code: str(build()) for code, build in _code_builders().items()}
        globals()[name] = table
        return table
    raise AttributeError(name)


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
    table = _keyed_builders() if plain == CODE else _code_builders()
    build = table.get(keyed_remedy if plain == CODE else plain)
    if build is not None:
        return cast("SafeText", build())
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


def require_declared_secret(config: dict, *, flag: str | None = None) -> None:
    """Refuse a keyed config that names no mask secret, from the config alone.

    `flag` is `--mask-secret`: it counts as the reference. This reads no source and no secret: a
    keyed config with no `mask_secret_ref` can never be admitted, so the run stops before the
    first source access. A declared reference is checked by the admission. A config the engine's
    parser rejects is left to the validate gate, so its own diagnostics come first.
    """
    from decoy_engine.config import PipelineConfigError, parse_pipeline_config
    from decoy_engine.keyprovider import KeyedStrategyRequiresSecret

    settings = config.get("global_settings")
    declared = flag is not None or (
        isinstance(settings, dict) and settings.get("mask_secret_ref") is not None
    )
    if declared:
        return
    try:
        parse_pipeline_config(config)
    except PipelineConfigError:
        return
    if config_is_keyed(config):
        raise KeyedStrategyRequiresSecret()
