"""The `fit` command: its help examples, and the header declaration it needs to run."""

from __future__ import annotations

import typer
from typer.core import TyperCommand
from typer.main import get_click_param
from typer.models import ParamMeta

from decoy.cli.fit._command import FIT_EPILOG
from decoy.cli.scanning import header_option, require_header_row
from decoy.ui.output import setup_output

_HELP = (
    "Required: does row 1 of the CSV hold the column names? fit takes the names from that row, "
    "so --no-header is refused: add a header row."
)


class FitCommand(TyperCommand):
    """The `fit` command, gated on the header declaration before its body runs.

    The body has no use for the value, so the option is declared and consumed here instead of
    lengthening the body's parameter list."""

    def __init__(self, name: str | None, **kwargs: object) -> None:
        super().__init__(name, **{**kwargs, "epilog": FIT_EPILOG})  # type: ignore[arg-type]
        option = header_option(_HELP)
        meta = ParamMeta(name="has_header", default=option, annotation=bool)
        self.params.insert(2, get_click_param(meta)[0])  # listed after SOURCE and --output

    def invoke(self, ctx: typer.Context) -> object:  # type: ignore[override]
        given = ctx.params.pop("has_header")
        if not given:
            flags = ctx.params
            state = setup_output(flags["json_"], flags["quiet"], flags["verbose"])
            require_header_row(state, "fit", given)
        return super().invoke(ctx)
