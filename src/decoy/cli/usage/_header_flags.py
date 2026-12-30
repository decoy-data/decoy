"""`fit` runs only on a CSV whose first row is declared to hold the column names.

The declaration gates the command and the body has no other use for it, so the command class
declares and consumes the option instead of lengthening the body's parameter list.
"""

from __future__ import annotations

from typing import cast

import typer
from typer.core import TyperCommand
from typer.main import get_click_param
from typer.models import ParamMeta

from decoy.ui.output import setup_output

_HELP = (
    "Required: does row 1 of the CSV hold the column names? fit takes the names from that row, "
    "so --no-header is refused: add a header row."
)


class FitCommand(TyperCommand):
    """The `fit` command, gated on the header declaration before its body runs."""

    def __init__(self, name: str | None, **kwargs: object) -> None:
        from decoy.cli.scanning import header_option  # scanning imports this package

        super().__init__(name, **kwargs)  # type: ignore[arg-type]
        meta = ParamMeta(name="has_header", default=header_option(_HELP), annotation=bool)
        self.params.append(get_click_param(meta)[0])

    def invoke(self, ctx: typer.Context) -> object:  # type: ignore[override]
        from decoy.cli.scanning import require_header_row

        given = cast("bool | None", ctx.params.pop("has_header"))
        if not given:
            flags = ctx.params
            state = setup_output(flags["json_"], flags["quiet"], flags["verbose"])
            require_header_row(state, "fit", given)
        return super().invoke(ctx)
