"""`--help` epilogs keep their lines.

Typer joins every line of an epilog paragraph with a space, so a table of options or a list of
examples written one per line prints as a single paragraph. This prints the epilog itself: a
paragraph with an indented line is laid out as written, and unindented prose still flows.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text
from typer import rich_utils
from typer.core import TyperCommand, TyperGroup


def laid_out(epilog: str) -> str:
    """The epilog as it is printed: hand-laid paragraphs kept, prose paragraphs on one line."""
    out = []
    for paragraph in epilog.strip("\n").split("\n\n"):
        lines = [line.rstrip() for line in paragraph.split("\n")]
        kept = any(line.startswith(" ") for line in lines)
        out.append(("\n" if kept else " ").join(lines))
    return "\n\n".join(out)


def keep_epilog_lines() -> None:
    """Make Typer's help of every command and group print its epilog with `laid_out`."""
    original = rich_utils.rich_format_help

    def rich_format_help(
        *,
        obj: TyperCommand | TyperGroup,
        ctx: typer.Context,
        markup_mode: rich_utils.MarkupModeStrict,
    ) -> None:
        epilog, obj.epilog = obj.epilog, None
        try:
            original(obj=obj, ctx=ctx, markup_mode=markup_mode)
        finally:
            obj.epilog = epilog
        if epilog:
            console = rich_utils._get_rich_console()
            console.print(Padding(rich_utils.highlighter(Text(laid_out(epilog))), 1))

    rich_utils.rich_format_help = rich_format_help  # type: ignore[assignment]
