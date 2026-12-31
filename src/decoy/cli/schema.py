"""`decoy schema` -- export the PipelineConfig JSON Schema.

Prints the full JSON Schema for the Decoy pipeline configuration to stdout.
Useful for editor integration, validation tooling, or generating a local
schema file for IDE auto-complete.
"""

from __future__ import annotations

import contextlib
import json as _json
from pathlib import Path
from typing import Optional

import typer

from decoy.cli.io import path_problem
from decoy.cli.lang import publish_text
from decoy.ui import stop_signals
from decoy.ui.output import (
    OutputMode,
    OutputState,
    emit_json,
    emit_json_document,
    setup_output,
)

_SCHEMA_EPILOG = """\
Examples:

  decoy schema
    Print the PipelineConfig JSON Schema to stdout.

  decoy schema -o decoy.schema.json
    Write the schema to a file (for editor / IDE integration).

  decoy schema --json
    Wrap the schema in the standard {command, status, schema} envelope.

See also: decoy validate, decoy list templates.
"""

SCHEMA_EPILOG = _SCHEMA_EPILOG


def _write_schema(state: OutputState, output: Path, content: str) -> None:
    """Replace `output` with the schema. A folder there, or no folder to put it in, is exit 1;
    a failed write is exit 3."""
    problem = path_problem(output.parent, file_okay=False, readable=False) or path_problem(
        output, exists=False, dir_okay=False, readable=False
    )
    if problem is not None:
        raise problem
    its_document = state.mode is OutputMode.json  # then the file is what the reader waits for
    with stop_signals.writing_document() if its_document else contextlib.nullcontext():
        publish_text(state, "schema", output, content, owner_only=False)


def schema(
    output: Optional[Path] = typer.Option(
        None,
        "--output",
        "-o",
        help="Write the schema to this file instead of stdout.",
        show_default=False,
        readable=False,  # an output: `/dev/stdout` on a pipe cannot be read
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Wrap the schema in a {command, status, schema} JSON envelope.",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Print the PipelineConfig JSON Schema to stdout."""
    state = setup_output(json_, quiet, verbose)

    from decoy_engine import PipelineConfig  # lazy import; engine may be heavy

    schema_dict = PipelineConfig.model_json_schema()

    if output is not None:
        # Compose --output and --json: when --json is set, write the envelope;
        # otherwise write the raw schema. Both go to the file, not stdout.
        if state.mode is OutputMode.json:
            content = _json.dumps({"command": "schema", "status": "ok", "schema": schema_dict})
        else:
            content = _json.dumps(schema_dict, indent=2)
        _write_schema(state, output, content)
        if state.mode is OutputMode.json:
            emit_json(state, {"command": "schema", "status": "ok"})  # no path: it is an operand
        return

    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "schema",
                "status": "ok",
                "schema": schema_dict,
            },
        )
        return

    if state.mode is OutputMode.quiet:
        return

    # Default mode: raw indented JSON so it pipes cleanly to a file.
    emit_json_document(state, schema_dict, indent=2)
