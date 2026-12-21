"""The one free-text prompt: every answer is recorded as an operand before it is checked.

`typer.prompt` with a `value_proc` runs the check inside Click, which prints the check's own
message when it fails, and that message can quote the answer. Here the answer is read first,
recorded (`operands.record`), and only then handed to the caller's check. A refused answer
prints fixed words and asks again, so a typed value never comes back in a retry line.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import typer

from decoy import operands
from decoy._safe_messages import fallback_text
from decoy.ui.output import emit_error, setup_output

T = TypeVar("T")

RETRY_LINE = "That answer was not accepted. Try again."
_RETRY = fallback_text("That answer was not accepted. Try again.")  # same words as RETRY_LINE


HIDDEN_DEFAULT = "press Enter to keep the value you gave"


def ask(
    label: str,
    *,
    default: str | None = None,
    check: Callable[[str], T] | None = None,
    hide_default: bool = False,
) -> str | T:
    """Ask for one line. Returns the answer, or `check(answer)` when a check is given.

    A check that raises `ValueError` or `typer.BadParameter` rejects the answer. The rejection
    text is dropped: it prints `RETRY_LINE` on stderr and the question comes back.

    `hide_default` is for a default derived from an operand (a path the user typed): the
    question shows `HIDDEN_DEFAULT` in its place and Enter still accepts it, so the text is
    never printed before a later refusal or abort.
    """
    shown = label if not (hide_default and default) else f"{label} [{HIDDEN_DEFAULT}]"
    while True:
        raw = typer.prompt(
            shown, default=default, type=str, show_default=not (hide_default and default)
        )
        operands.record(raw, operands.Source.PROMPT)
        if check is None:
            return str(raw)
        try:
            return check(str(raw))
        except (ValueError, typer.BadParameter):
            emit_error(setup_output(False, False, False), "prompt", _RETRY)
