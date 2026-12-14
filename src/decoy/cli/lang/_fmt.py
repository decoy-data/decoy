"""`decoy fmt FILE`: print, check or rewrite a `.decoy` file in the canonical layout."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from decoy._config_file import ConfigFileError, is_decoy_path, read_decoy_text
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.lang._shared import lang_problems, publish_text, refuse, refuse_read
from decoy.ui.output import OutputMode, OutputState, emit_json, setup_output
from decoy.ui.usage_text import TypedBadParameter, safe_text_class

FMT_EPILOG = """\
Examples:

  decoy fmt pipeline.decoy            Print the file in the canonical layout.

  decoy fmt pipeline.decoy --write    Rewrite the file in place; its mode is kept.

  decoy fmt pipeline.decoy --check    Exit 1 when the file would change; write nothing.
"""


def fmt_command(
    file: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="The .decoy file to format.",
        show_default=False,
    ),
    write: bool = typer.Option(False, "--write", "-w", help="Replace the file with the result."),
    check: bool = typer.Option(
        False, "--check", help="Exit 1 when the file would change. Writes nothing."
    ),
    json_: bool = typer.Option(False, "--json", help="Emit a JSON result instead of text."),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logs on stderr."),
) -> None:
    """Format a .decoy file: one layout, no options, every comment and `?` mark kept.

    Without a flag the formatted program goes to stdout and the file is not touched. `--write`
    replaces the file only when its text changes. The result parses to the same program as the
    input and holds every comment, or the command refuses. A syntax error exits 1 with its line
    and column and never quotes the file.
    """
    state = setup_output(json_, quiet, verbose)
    if write and check:
        raise TypedBadParameter(
            lambda: safe_text_class().const("--write and --check cannot be used together.")
        )
    if not is_decoy_path(file):
        raise TypedBadParameter(lambda: safe_text_class().const("fmt takes a .decoy file."))

    text, formatted = _read_and_format(state, file)
    changed = formatted != text
    if write and changed:
        publish_text(state, "fmt", file, formatted)
    needs_format = check and changed

    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "fmt",
                "status": "needs_format" if needs_format else "ok",
                "file": str(file),
                "changed": changed,
            },
        )
    elif state.mode is OutputMode.default:
        if not (write or check):
            sys.stdout.write(formatted)
        else:
            state.console.print(_verdict(changed, write), str(file), markup=False)
    if needs_format:
        raise typer.Exit(code=EXIT_INPUT)


def _read_and_format(state: OutputState, file: Path) -> tuple[str, str]:
    """The file's text and its formatted text, or a refusal that exits."""
    # Imported here, not at module level: every `decoy` run loads this module for the command
    # tree, and only this command needs the compiler.
    from decoy.lang import LangError, format_text

    failure: ConfigFileError | OSError | None = None
    text = ""
    try:
        text = read_decoy_text(file)
    except (ConfigFileError, OSError) as exc:
        failure = exc
    if failure is not None:
        refuse_read(state, "fmt", failure)

    broken: LangError | None = None
    formatted = ""
    try:
        formatted = format_text(text)
    except LangError as exc:
        broken = exc
    if broken is not None:
        refuse(state, "fmt", lang_problems(broken))
    return text, formatted


def _verdict(changed: bool, write: bool) -> str:
    if not changed:
        return "Already formatted:"
    return "Formatted:" if write else "Would change:"
