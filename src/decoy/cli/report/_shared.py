"""Helpers every ``decoy report`` subcommand shares: the report writer and the manifest loader."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import typer

from decoy._atomic import WriteMode, write_local_target
from decoy.cli.evidence import (
    ManifestError,
    manifest_text,
    read_manifest,
)
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import ReportTarget
from decoy.ui.output import OutputState, emit_error
from decoy.ui.summary import (
    announce_report,
)

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _write_out(state: OutputState, target: ReportTarget, text: str) -> Path | None:
    """Write a report file (owner-only); a typed target refuses on failure, a default only warns."""
    with target.recording():
        for path in target.paths:
            write_local_target(path, text.encode("utf-8"), WriteMode.REPLACE)
    return announce_report(state, target)


def _load_manifest(
    path: Path, state: OutputState, command: str, project: Path | None = None
) -> dict[str, Any]:
    """Read a manifest through the shared strict reader. Exit with EXIT_INPUT on a refusal."""
    try:
        return read_manifest(path, project)
    except ManifestError as exc:
        refusal = exc
    # Written outside the handler: the refusal carries no chained context.
    how = _produce_hint() if refusal.kind == "missing" else None
    emit_error(state, command, manifest_text(refusal), hint=how)
    raise typer.Exit(code=EXIT_INPUT)


def refuse_format(state: OutputState, command: str) -> NoReturn:
    """The one refusal of a report format other than html or markdown.

    The rejected word is never shown; the accepted ones are fixed text."""
    emit_error(state, command, _unknown_format(), hint=_format_hint())
    raise typer.Exit(code=EXIT_INPUT)


def _unknown_format() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("unknown report format."))


def _format_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("use 'html' or 'markdown'."))


def _produce_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "produce an evidence file with decoy run pipeline.yaml --evidence-out evidence.json"
        ),
    )
