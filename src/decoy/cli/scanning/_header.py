"""The `--has-header/--no-header` declaration: the option, and the rule of a fit.

A scan reads a headerless file with `--column-names`, so its own rule sits with the other source
rules (`_multi`). A fit takes its column names from row 1 only, so it runs on a declared header
and nothing else.
"""

from __future__ import annotations

from typing import Any

import typer

from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.scanning import _scan_text
from decoy.ui.output import OutputState, emit_error


def header_option(help_text: str) -> Any:
    """The one declaration of the flag pair: not given is None, so no command guesses."""
    return typer.Option(None, "--has-header/--no-header", help=help_text)


def require_header_row(state: OutputState, command: str, has_header: bool | None) -> None:
    """Exit 1 unless row 1 of the file is declared to hold the column names. Reads nothing."""
    if has_header:
        return
    refusal = _scan_text.fit_header_unsaid if has_header is None else _scan_text.fit_needs_header
    message, hint_text = refusal()
    emit_error(state, command, message, hint=hint_text)
    raise typer.Exit(code=EXIT_INPUT)
