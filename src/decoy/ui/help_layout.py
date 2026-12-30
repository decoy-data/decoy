"""`--help` epilogs keep their lines.

Typer joins every line of an epilog paragraph with a space, so a table of options or a list of
examples written one per line prints as a single paragraph. This prints the epilog itself: a
paragraph with an indented line is laid out as written, and unindented prose still flows.
"""

from __future__ import annotations

from typing import TypeVar

from rich.padding import Padding
from rich.text import Text
from typer import rich_utils
from typer.core import TyperCommand, TyperGroup

_Command = TypeVar("_Command", TyperCommand, TyperGroup)


def laid_out(epilog: str) -> str:
    """The epilog as it is printed: hand-laid paragraphs kept, prose paragraphs on one line."""
    out = []
    for paragraph in epilog.strip("\n").split("\n\n"):
        lines = [line.rstrip() for line in paragraph.split("\n")]
        kept = any(line.startswith(" ") for line in lines)
        out.append(("\n" if kept else " ").join(lines))
    return "\n\n".join(out)


def keep_epilog_lines(command: _Command) -> _Command:
    """Make `command`, one of Decoy's own, print its epilog with `laid_out`. Returns it.

    Set on the command itself, so no other Typer program in the process is touched.
    """
    original = command.format_help

    def format_help(*args: object) -> None:  # (ctx, formatter), passed on as they came
        epilog, command.epilog = command.epilog, None
        try:
            original(*args)  # type: ignore[arg-type]
        finally:
            command.epilog = epilog
        if epilog:
            console = rich_utils._get_rich_console()
            console.print(Padding(rich_utils.highlighter(Text(laid_out(epilog))), 1))

    command.format_help = format_help  # type: ignore[method-assign]
    return command
