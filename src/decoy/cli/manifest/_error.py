"""`ManifestError`: the refusal of an evidence manifest the verifier will not read (F31 AC3b-2).

The plain `message` is the string view for library callers. A command prints `manifest_refusal`,
the one selection rule for every report consumer: the typed text a trusted producer stored, else
one fixed sentence. Never `message` or `str(exc)`.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from decoy._safe_messages import (
    FallbackText,
    fallback_text,
    message_of,
    render,
    store_builder,
    store_text,
)
from decoy.cli.manifest import _text
from decoy.safe_url import display_text

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

_FALLBACK = fallback_text("the evidence manifest could not be read")


class ManifestError(ValueError):
    """A manifest the verifier will not read. `kind` is a fixed label; `message` names fields
    and files, never a recorded value. A table key in a field name is shown by its safe form.

    `text` is the typed text a trusted producer built, or a builder run when first shown; an
    error built without it prints one fixed sentence."""

    def __init__(
        self, kind: str, message: str, *, text: SafeText | Callable[[], SafeText] | None = None
    ) -> None:
        message = display_text(message)
        super().__init__(message)
        self.kind = kind
        self.message = message
        if callable(text):
            store_builder(self, text, _FALLBACK)
        elif text is not None:
            store_text(self, text, site="ManifestError")


def manifest_refusal(exc: ManifestError) -> str:
    """The text a command prints for `exc`: its stored typed text, else the fixed sentence."""
    kept = message_of(exc)
    return render(kept if kept is not None else _FALLBACK)


def manifest_text(exc: ManifestError) -> SafeText | FallbackText:
    """The typed text of `exc` for a sink that takes typed text: stored text, else the fixed sentence."""
    kept = message_of(exc)
    return kept if kept is not None else _FALLBACK


def _segments(field: tuple[str, ...] | str) -> tuple[str, ...]:
    """A legacy string field is one untrusted segment, never a sequence of characters."""
    return (field,) if isinstance(field, str) else field


def malformed_error(
    parts: tuple[str, ...] | str, rule: str, typed_rule: str | None = None
) -> ManifestError:
    """`parts` are the field's segments: the group, then a table key and a leaf when it has them.

    `typed_rule` names the closed sentence the typed text uses when `rule` carries variable words."""
    parts = _segments(parts)
    field = ".".join(display_text(part) for part in parts)
    return ManifestError(
        "malformed",
        f"evidence manifest is malformed: `{field}` {rule}.",
        text=partial(_text.malformed, parts, typed_rule or rule),
    )


def outside_project_error(field: tuple[str, ...] | str) -> ManifestError:
    field = _segments(field)
    shown = ".".join(display_text(part) for part in field)
    return ManifestError(
        "path_outside_project",
        f"evidence manifest is malformed: `{shown}` must name a file inside the project, "
        'written with "/".',
        text=partial(_text.outside_project, field),
    )
