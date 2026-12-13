"""Compiler diagnostics for the Decoy language.

A diagnostic carries a public code, a message and a source position. Messages name words of the
language, strategies, tables and columns, never a value the config holds.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from decoy._display import Loc
from decoy._safe_messages import (
    SafeMessageError,
    loc_text,
    name_text,
    token_text,
)
from decoy._safe_slots import count_slot
from decoy.lang._codes import NOT_CONVERTIBLE, Code

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


@dataclass(frozen=True)
class Span:
    """A 1-based source position: where a construct starts and ends."""

    line: int
    column: int
    end_line: int
    end_column: int


# Config path to the source span that produced it, built during lowering.
SourceMap = dict[tuple[Any, ...], "Span"]


@dataclass(frozen=True)
class Diagnostic:
    code: str  # public, `lang.*`
    message: str
    span: Span | None = None
    hint: str | None = None
    # The engine's own code when the engine refused the compiled pipeline (`lang.config`); the
    # message never carries the engine's prose.
    engine_code: str | None = None
    # The message as typed text; `message` is its plain view. `None` only for a diagnostic built
    # by hand, which a sink then refuses.
    text: SafeText | None = field(default=None, compare=False, repr=False)


def _semicolons(texts: Sequence[SafeText]) -> SafeText:
    """`texts` joined with `; `. Every part is already typed text."""
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for part in texts:
        out = (
            part
            if out is None
            else cast(
                "SafeText",
                SafeText.literal_template("{head}; {tail}", texts={"head": out, "tail": part}),
            )
        )
    return cast("SafeText", out)


class LangError(SafeMessageError):
    """A `.decoy` program that does not compile. Holds every problem found, in source order.

    The text is every diagnostic's typed text, `; ` apart. A diagnostic with no typed text is a
    sink miss: strict checks raise, production keeps no text and shows the class label."""

    def __init__(self, diagnostics: list[Diagnostic]) -> None:
        self.diagnostics = tuple(diagnostics)
        typed = [d.text for d in diagnostics]
        if diagnostics and all(t is not None for t in typed):
            super().__init__(_semicolons(cast("list[SafeText]", typed)), site="lang.LangError")
        else:
            super().__init__("; ".join(d.message for d in diagnostics), site="lang.LangError")


# The slots that echo a word the program wrote. The others hold fixed words, a count, or the
# engine's value-free config text, and keep their text.
_TOKEN_SLOTS = frozenset(
    {
        "called", "column", "columns", "connector", "found", "key", "keys", "name", "operator",
        "parent", "setting", "strategy", "table", "word", "written",
    }
)  # fmt: skip


def _slot_text(key: str, value: object) -> SafeText:
    """One field as typed text. A token slot goes through the display rule (a bare word shows,
    anything else is `<withheld>`), a list slot element by element, a count as a count, and an
    exact `SafeText` as it is. Any other text is a fixed word of the compiler (a block kind, a
    role) and goes through the closed-word rule."""
    from decoy_engine.safe_output import SafeText

    if type(value) is SafeText:
        return value
    if type(value) is int:
        return cast("SafeText", SafeText.literal_template("{n}", counts={"n": count_slot(value)}))
    if isinstance(value, str):
        return name_text(value) if key in _TOKEN_SLOTS else token_text(value)
    if key in _TOKEN_SLOTS and isinstance(value, (list, tuple)):
        out: SafeText | None = None
        for item in value:
            part = name_text(item)
            out = (
                part
                if out is None
                else cast(
                    "SafeText",
                    SafeText.literal_template("{head}, {tail}", texts={"head": out, "tail": part}),
                )
            )
        return out if out is not None else cast("SafeText", SafeText.const(""))
    raise TypeError(f"slot {key} holds no typed text")


class _Slots(Mapping[str, "SafeText"]):
    """The caller's fields as typed slots, minted when a message asks for one."""

    def __init__(self, fields: Mapping[str, object]) -> None:
        self._fields = fields

    def __getitem__(self, key: str) -> SafeText:
        return _slot_text(key, self._fields[key])

    def __iter__(self) -> Iterator[str]:
        return iter(self._fields)

    def __len__(self) -> int:
        return len(self._fields)


def _message(code: Code, fields: Mapping[str, object]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", code.build(SafeText, _Slots(fields)))


def diagnostic(
    code: Code, span: Span | None = None, hint: str | None = None, **fields: object
) -> Diagnostic:
    """The one place a `Diagnostic` is built. `fields` fill the `{name}` slots of the message."""
    text = _message(code, fields)
    return Diagnostic(code.code, str(text), span, hint, text=text)


def fail(
    code: Code, span: Span | None = None, hint: str | None = None, **fields: object
) -> LangError:
    return LangError([diagnostic(code, span, hint, **fields)])


def render(diagnostic: Diagnostic, filename: str = "<input>") -> str:
    """One diagnostic as text: `file:line:column: error[code]: message`, then its hint.

    The source line is never shown: the CLI's rule is that an error does not quote the config."""
    where = filename
    if diagnostic.span is not None:
        where = f"{filename}:{diagnostic.span.line}:{diagnostic.span.column}"
    engine = f" [{diagnostic.engine_code}]" if diagnostic.engine_code else ""
    lines = [f"{where}: error[{diagnostic.code}]: {diagnostic.message}{engine}"]
    if diagnostic.hint:
        lines.append(f"  hint: {diagnostic.hint}")
    return "\n".join(lines)


def _with_path(path: str, message: SafeText) -> SafeText:
    """`message` led by the config location, each segment through the display rule."""
    from decoy_engine.safe_output import SafeText

    place = Loc.tokenize(path, names=("<withheld>",))
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path}: {message}", texts={"path": loc_text(place), "message": message}
        ),
    )


class ConvertError(SafeMessageError):
    """A config that cannot be written as a `.decoy` program, with the registry `Code` that says
    why. `path` names the config location and `message` holds no value from the config."""

    def __init__(self, code: Code, path: str = "", **fields: object) -> None:
        self.code = code
        # `path` is built by the caller from segments that already passed `shown`; it is split
        # again into segments, each through the display rule, to become typed text.
        self.path = path
        message = _message(code, fields)
        self.message = str(message)
        self.typed = message
        if path:
            self.typed = _with_path(path, message)
        super().__init__(self.typed, site="lang.ConvertError")

    @property
    def diagnostic(self) -> Diagnostic:
        """The error as a diagnostic, so it is shown by the one `render` path. The code is
        `lang.not_convertible`: what the caller of the converter sees, whatever block refused."""
        return diagnostic(NOT_CONVERTIBLE, reason=self.typed)
