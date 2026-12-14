"""The `--vault` transaction of `decoy run`: usage and write errors, and the durable commit."""

from __future__ import annotations

import binascii
from pathlib import Path
from typing import TYPE_CHECKING, cast

from decoy._atomic import destination_entry
from decoy._safe_messages import SafeMessageError
from decoy._safe_slots import count_slot
from decoy.cli.run._context import ParameterRefusal
from decoy.ui.usage_text import safe_text_class

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


class _VaultUsageError(Exception):
    """--vault on a config that cannot vault; user error (exits EXIT_INPUT)."""


def vault_write_failed_text() -> SafeText:
    """The one sentence of a vault that could not be made durable (exit 3)."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "vault_write_failed: the vault could not be written durably, so no masked output "
            "was written. Check the vault's directory (free space, permissions) and re-run."
        ),
    )


class _VaultWriteError(SafeMessageError):
    """The vault could not be made durable (exits EXIT_RUNTIME); its text is constant."""


class _ChunkedVaultError(Exception):
    """--chunked with --vault; user error (exits EXIT_INPUT).

    A chunked stream writes each output chunk before the vault that re-identifies it
    exists, so the engine refuses a chunked entry with a vault writer
    (`vault_requires_resident_output`). The CLI refuses first, before any work."""


_CHUNKED_VAULT_MESSAGE = (
    "chunked runs cannot write a token vault; rerun without --chunked or without --vault"
)


VAULT_COMMIT_FAILED_HINT = (
    "the vault file was left in place and no output was written; remove the vault file "
    "before rerunning, or the rerun is refused with vault_exists."
)


def refuse_existing_vault(vault: Path) -> None:
    """Refuse a `--vault` path that is taken, before any source loads.

    Raises the engine's own `vault_exists` error so the text and exit code match the
    engine's refusal. The engine's exclusive link stays the authority: this only saves the
    masking work (and a leaked output) when the answer is already known.
    """
    import os

    from decoy_engine import VaultError, reasons

    if os.path.lexists(vault):
        raise VaultError(
            code=reasons.runtime.VAULT_EXISTS,
            message=reasons.get("runtime", reasons.runtime.VAULT_EXISTS).summary,
        )


def _commit_vault(vault_writer, vault: Path) -> None:
    """Publish the vault before any output: the engine owns the durable, exclusive publish.

    Engine 0.24.0 writes a private stage, fsyncs it, links it to the vault name (an existing
    vault is refused with `vault_exists`, never overwritten) and fsyncs the directory. Its
    own failures are coded and value-free and pass through. Any other failure is reported as
    the constant `vault_write_failed` text, because an OSError's text names the path.
    """
    from decoy_engine import VaultError

    failed = False
    try:
        vault_writer.write(destination_entry(vault))
    except VaultError:
        raise
    except Exception:
        failed = True
    if failed:
        # Raised outside the handler: an OSError's text names the path.
        raise _VaultWriteError(vault_write_failed_text())


def _build_resolver(master_key_hex: str | None, key_label: str | None, raw_cfg: dict | None, state):
    """Construct the engine-facing ``derive_key`` resolver, or None when no
    master key was supplied. Keeps the legacy seeded fallback default so
    runs without a key behave exactly as before.

    ``raw_cfg`` is accepted (and unused) for call-site symmetry with the
    other pre-flight helpers that share the one parsed YAML dict; it used
    to feed a top-level YAML ``key_label:`` reader. This function runs
    early (the run() body calls it ~L307), BEFORE ``PipelineConfig
    .model_validate`` (~L371), so that reader could observe a top-level
    ``key_label:`` value -- but model_validate then runs on the same raw
    dict and PipelineConfig's ``extra="forbid"`` rejects the unknown field,
    so a config carrying it could never reach a successful run regardless
    of what the reader returned. The reader was therefore dead and
    misleading; it is removed. ``--key-label`` is the only live source
    (doc/config mismatch fix, see `decoy explain keys`).
    """
    if master_key_hex is None:
        return None

    raw = master_key_hex.strip()
    if raw.lower().startswith("0x"):
        raw = raw[2:]
    try:
        master = bytes.fromhex(raw)
    except (ValueError, binascii.Error):
        # Raised outside the handler. The parser's own detail is left out: it names a position.
        master = None
    if master is None:
        raise ParameterRefusal(
            lambda: safe_text_class().const(
                "--master-key must be valid hex. Generate one via: "
                "python -c 'import secrets; print(secrets.token_hex(32))'"
            ),
            param="master_key",
        )
    size = len(master)
    if size != 32:
        raise ParameterRefusal(
            lambda: safe_text_class().literal_template(
                "--master-key must decode to 32 bytes (got {size}).",
                counts={"size": count_slot(size)},
            ),
            param="master_key",
        )

    if not key_label:
        raise ParameterRefusal(
            lambda: safe_text_class().const(
                "--master-key requires a --key-label. Pick a stable namespace "
                "string like 'customers_q4'."
            ),
            param="key_label",
        )

    from decoy_engine import make_key_resolver

    return make_key_resolver(master, key_label)
