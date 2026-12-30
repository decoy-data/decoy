"""`fit --has-header` and `--no-header`: refused by name, with the reason.

`scan` and `init` require a header flag, so users give it to `fit` too. They are not options of
`fit`; when the parser says so, the usage error says why.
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
        # Only the parser knows whether a word is an option or the value of one, so its own
        # unknown-option error decides. Click's class is matched by name, as `usage_text` does.
        try:
            return super().parse_args(ctx, args)
        except typer.BadParameter.__base__ as exc:  # type: ignore[misc]
            unknown = getattr(exc, "option_name", None)
            if type(exc).__name__ != "NoSuchOption" or unknown not in _HEADER_FLAGS:
                raise
        raise TypedBadParameter(lambda: _text(), ctx=ctx)
