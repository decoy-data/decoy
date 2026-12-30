"""`fit --has-header` and `--no-header`: refused by name, with the reason.

`scan` and `init` require a header flag, so users give it to `fit` too. The command line is
compared with these two fixed words before it is parsed; they are not options of `fit`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import typer
from typer.core import TyperCommand

from decoy.ui.usage_text import TypedBadParameter

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

_HEADER_FLAGS = frozenset({"--has-header", "--no-header"})


def _text() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "fit takes no --has-header or --no-header: row 1 of the source is always read as "
            "the column names."
        ),
    )


class FitCommand(TyperCommand):
    """The `fit` command, which says why it takes no header flag."""

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:  # type: ignore[override]
        options = args[: args.index("--")] if "--" in args else args
        if not ctx.resilient_parsing and _HEADER_FLAGS.intersection(options):
            raise TypedBadParameter(lambda: _text(), ctx=ctx)
        return super().parse_args(ctx, args)
