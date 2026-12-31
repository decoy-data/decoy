"""What `decoy unmask --vault` concludes about the pair before it reads it, and after."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import typer

from decoy._safe_messages import text_of
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import (
    LayoutError,
    Pair,
    VaultOrigin,
    config_sha256,
    pipeline_identity,
    vault_origin,
)
from decoy.cli.reports import _vault_text as vault_text
from decoy.ui.output import OutputState, emit_error

if TYPE_CHECKING:
    from decoy._safe_messages import FallbackText, SafeText
    from decoy.cli.io import PipelineRef

# The CLI's code for a run folder record that names another pipeline, vault or table.
_ORIGIN_MISMATCH = "vault_origin_mismatch"


@dataclass(frozen=True)
class Judged:
    """The files to read, what the engine is told and what the report says."""

    source: Path
    vault_path: str | None = None
    origin: str | None = None  # `proven`, `stated` or nothing
    pair: Pair | None = None

    @property
    def reported(self) -> str | None:
        return None if self.pair is None else self.origin or "not_proven"


def judge_vault(
    state: OutputState,
    masked: Path,
    vault: Path | None,
    data: bytes,
    raw: dict[str, Any],
    table: str,
    *,
    ref: PipelineRef,
    same_run: bool,
) -> Judged:
    """Judge the vault for the file. A contradiction in the record ends the command here."""
    if vault is None:
        return Judged(masked)
    try:
        project, name = pipeline_identity(ref.yaml, raw.get("name"), ref.project)
    except LayoutError as exc:
        # A name that another pipeline holds is refused here, as `run` refuses it.
        _refuse(state, text_of(exc), code=exc.code)
    try:
        pair = Pair.of(masked, vault)
        found = vault_origin(
            pair,
            pipeline_sha256=config_sha256(data),
            targets=raw.get("targets"),
            table=table,
            pipeline=(project.root, name.yaml_rel),
        )
    except OSError as exc:
        _refuse(state, vault_text.unmask_unreadable(exc), code=None)
    refused = {
        VaultOrigin.OTHER_PIPELINE: vault_text.file_of_another_pipeline,
        VaultOrigin.OTHER_VAULT: vault_text.vault_of_another_run,
        VaultOrigin.OTHER_TABLE: vault_text.file_of_another_table,
    }.get(found)
    if refused is not None:
        _refuse(state, refused(), code=_ORIGIN_MISMATCH)
    origin = "proven" if found is VaultOrigin.PROVEN else "stated" if same_run else None
    return Judged(pair.masked, str(pair.vault), origin, pair)


def _refuse(state: OutputState, message: SafeText | FallbackText, *, code: str | None) -> NoReturn:
    emit_error(state, "unmask", message, code=code)
    raise typer.Exit(code=EXIT_INPUT)


def refuse_changed(state: OutputState, judged: Judged) -> None:
    """Before anything is written: the two files still hold the bytes that were judged."""
    if judged.pair is not None and judged.pair.changed():
        _refuse(state, vault_text.changed_while_read(), code=_ORIGIN_MISMATCH)
