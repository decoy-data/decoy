"""Compiler diagnostics for the Decoy language.

A diagnostic carries a public code, a message and a source position. Messages name words of the
language, strategies, tables and columns, never a value the config holds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from decoy._display import shown_list
from decoy.lang._codes import NOT_CONVERTIBLE, Code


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


class LangError(Exception):
    """A `.decoy` program that does not compile. Holds every problem found, in source order."""

    def __init__(self, diagnostics: list[Diagnostic]) -> None:
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(d.message for d in diagnostics))


# The slots that echo a word the program wrote. The others hold fixed words, a count, or the
# engine's value-free config text, and keep their text.
_TOKEN_SLOTS = frozenset(
    {
        "called", "column", "columns", "connector", "found", "key", "keys", "name", "operator",
        "parent", "setting", "strategy", "table", "word", "written",
    }
)  # fmt: skip


def _shown_fields(fields: dict[str, object]) -> dict[str, object]:
    """The slot values, with each token slot through the display rule: a word the program wrote
    (a connector, an option key, a name) shows only when it is a bare word."""
    return {
        k: shown_list(v) if k in _TOKEN_SLOTS and isinstance(v, str) else v
        for k, v in fields.items()
    }


def diagnostic(
    code: Code, span: Span | None = None, hint: str | None = None, **fields: object
) -> Diagnostic:
    """The one place a `Diagnostic` is built. `fields` fill the `{name}` slots of the message."""
    return Diagnostic(code.code, code.message.format(**_shown_fields(fields)), span, hint)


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
    lines = [f"{where}: error[{diagnostic.code}]: {diagnostic.message}"]
    if diagnostic.hint:
        lines.append(f"  hint: {diagnostic.hint}")
    return "\n".join(lines)


class ConvertError(Exception):
    """A config that cannot be written as a `.decoy` program, with the registry `Code` that says
    why. `path` names the config location and `message` holds no value from the config."""

    def __init__(self, code: Code, path: str = "", **fields: object) -> None:
        self.code = code
        self.path = path
        self.message = code.message.format(**_shown_fields(fields))
        super().__init__(f"{path}: {self.message}" if path else self.message)

    @property
    def diagnostic(self) -> Diagnostic:
        """The error as a diagnostic, so it is shown by the one `render` path. The code is
        `lang.not_convertible`: what the caller of the converter sees, whatever block refused."""
        return diagnostic(NOT_CONVERTIBLE, reason=str(self))
