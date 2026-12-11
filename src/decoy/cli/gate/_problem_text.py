"""The fixed text of a config problem and of a compile warning, never the engine's prose."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, cast

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


class _CodedProblem(Protocol):
    """What `problem_text` reads: the code, and the text only for a checked loader code."""

    @property
    def code(self) -> str: ...

    @property
    def text(self) -> str: ...


def problem_text(problem: _CodedProblem) -> SafeText | str:
    """The text of one config problem: its code's fixed catalog summary, never the engine's prose.

    The engine writes a table, column or source name into the prose of some refusals, so only
    the catalog entry for the code shows; the place is the finding's `Loc`. A code the catalog
    does not know gets one fixed line. Only the loader codes `is_checked_text_code` names pass their
    own text: it is built from checked slots, with the line and column. `lang.config` is not
    one of them. This is the only reader of a config problem's `.text`.
    """
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    from decoy._loader_text import is_checked_text_code

    code = str(problem.code)
    if is_checked_text_code(code):
        return str(problem.text)
    namespace, _, rest = code.partition(".")
    summary = safe_reason_summary("config", code) or (
        safe_reason_summary(namespace, rest) if rest else None
    )
    if summary is not None:
        return cast("SafeText", summary)
    return cast("SafeText", SafeText.const("The config has an error at this place."))


def compile_warning_text() -> SafeText:
    """The one fixed line for a compile warning; the engine's own text can name a value."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("The plan compiled with a warning."))
