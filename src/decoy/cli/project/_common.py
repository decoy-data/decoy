"""Output shared by the `decoy project` commands: refusals and warnings, human and `--json`."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, NoReturn

import typer

from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import LayoutWarning
from decoy.ui.output import OutputMode, OutputState, emit_error
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def warning_records(warnings: Iterable[LayoutWarning]) -> list[dict[str, str]]:
    """The `--json` form of a warning: its registry code and fixed message."""
    return [{"code": w.code, "message": w.message} for w in warnings]


def print_warnings(state: OutputState, warnings: Iterable[LayoutWarning]) -> None:
    """Warnings on stderr for a human reader; `--json` carries them in the envelope instead."""
    if state.mode is OutputMode.default or state.verbose:
        for w in warnings:
            state.err_console.print(warn("warning:"), w.code, w.message, markup=False)


def refuse(
    state: OutputState,
    command: str,
    message: SafeText,
    *,
    code: str | None = None,
    exit_code: int = EXIT_INPUT,
) -> NoReturn:
    """Print one refusal through `emit_error` and exit; `--quiet` stays silent here.

    `command` is the command's own literal name, so the `--json` command-name sentry can read
    it. `message` is typed text. `code` is a `layout.*` code.
    """
    if state.mode is not OutputMode.quiet:
        emit_error(state, command, message, code=code)
    raise typer.Exit(code=exit_code)
