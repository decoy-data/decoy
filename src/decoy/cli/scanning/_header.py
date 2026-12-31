"""The `--has-header/--no-header` declaration: the option, and the rule of a fit.

A scan reads a headerless file with `--column-names`, so its own rule sits with the other source
rules (`_multi`). A fit takes its column names from row 1 only, so it runs on a declared header
and nothing else.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer

from decoy.cli._sources import scan_prepared_sources
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.scanning import _scan_text
from decoy.cli.scanning._engine_call import scan_descriptors
from decoy.ui.output import OutputState, emit_error


def header_option(help_text: str) -> bool | None:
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


def scan_first_row(declared: dict[str, Any]) -> tuple[list[str], bool]:
    """The field names a scan of one row reads from the `declared` source, and whether the scan
    takes row 1 for data: it then writes positions (`c0`) for the names. `declared` holds an
    absolute path. A file that cannot be read raises what the scan raises."""
    from decoy_engine.reasons.warning import SCAN_HEADER_SUSPECT

    prepared = scan_prepared_sources(
        {"sources": {"data": declared}}, base_dir=Path(declared["path"]).parent
    )
    table = scan_descriptors(prepared, rows=1, strategy="head", integrity=False).core["tables"][0]
    suspect = any(w["code"] == str(SCAN_HEADER_SUSPECT) for w in table["warnings"])
    return [field["name"] for field in table["fields"]], suspect
