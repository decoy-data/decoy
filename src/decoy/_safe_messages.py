"""The one check every text sink calls before it prints or sends error text.

`checked` lets an exact `SafeText` through. Anything else (`WITHHELD`, a plain `str`, `None`) is
a sink miss: under the engine's strict switch it raises `SinkMissError`, in production it logs one
value-free warning per site and exception type and returns a fixed label. `checked_or_legacy_str`
also lets an exact plain `str` through, for commands not yet typed. The engine loads on first use,
never at import.
"""

from __future__ import annotations

import errno
import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import class_label, count_slot, is_decoy_class, name_slot, token_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText as SafeText

_LOG = logging.getLogger(__name__)
_warned: set[tuple[str, str]] = set()


class SinkMissError(TypeError):
    """Raised under strict checks when a sink got text that is not safe text."""

    def __init__(self, site: str) -> None:
        super().__init__(f"text at {site} is not safe text")
        self.site = site


def label_of(exc: BaseException) -> SafeText:
    """The closed label of `exc`: its class name when defined under `decoy.`, else the engine's."""
    from decoy_engine.safe_output import SafeName, SafeText, safe_error_label

    name = class_label(type(exc)) if is_decoy_class(type(exc)) else None
    if isinstance(name, SafeName):
        return cast("SafeText", SafeText.literal_template("{name}", names={"name": name}))
    return safe_error_label(exc)


def failure_text(exc: BaseException) -> SafeText:
    """The outbound text for an exception caught at a command boundary.

    An engine error shows its own typed text or catalog summary (`render_failure`); any other
    class shows its closed label. Never `str(exc)`, `args` or `.message`.
    """
    from decoy_engine import DecoyError
    from decoy_engine.safe_output import render_failure

    return render_failure(exc) if isinstance(exc, DecoyError) else label_of(exc)


def own_text(exc: BaseException) -> SafeText:
    """The typed text a CLI class was raised with, else `failure_text`. No code, no `str(exc)`."""
    kept = message_of(exc)
    return kept if kept is not None else failure_text(exc)


def coded_failure(exc: BaseException) -> SafeText:
    """`<code>: <text>` for a failure at a command boundary, `<text>` when it has no code.

    The text is the typed text a CLI class was raised with (`message_of`), else the engine's own
    typed text or catalog summary, else the closed label (`failure_text`). Never `str(exc)`,
    `args` or `.message`. The code is the error's registry code when it has one.
    """
    text = own_text(exc)
    code = getattr(exc, "code", None)
    return coded(str(code), text) if isinstance(code, str) and code else text


def record_sink_miss(site: str, exc: BaseException | None = None) -> SafeText:
    """Handle text that failed the check. Never prints or logs the text."""
    from decoy_engine.safe_output import SafeText, strict_checks_enabled

    if strict_checks_enabled():
        raise SinkMissError(site)
    key = (site, "-" if exc is None else type(exc).__name__)
    if key not in _warned:
        _warned.add(key)
        _LOG.warning("unchecked text withheld at %s (exception type %s)", *key)
    if exc is not None:
        try:
            return label_of(exc)
        except (
            AttributeError,
            ImportError,
            LookupError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            pass  # the hook must not take a command down; fall to the fixed text
    return cast("SafeText", SafeText.const("Operation failed."))


def checked(value: object, *, site: str, exc: BaseException | None = None) -> SafeText:
    """`value` when it is an exact `SafeText`, else the sink-miss result."""
    from decoy_engine.safe_output import SafeText

    if type(value) is SafeText:
        return value
    return record_sink_miss(site, exc)


def checked_or_legacy_str(
    value: object, *, site: str, exc: BaseException | None = None
) -> SafeText | str:
    """Like `checked`, but an exact plain `str` passes unchanged."""
    if type(value) is str:
        return value
    return checked(value, site=site, exc=exc)


def render(text: SafeText | str) -> str:
    """The plain text. Call it only inside a sink, after the check."""
    return str(text)


def name_text(name: str) -> SafeText:
    """One table or column name as typed text (`<withheld>` when the name rule refuses it)."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.literal_template("{name}", names={"name": name_slot(name)}))


def token_text(token: str) -> SafeText:
    """One closed-vocabulary word (a reason code, a version) as typed text."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.literal_template("{t}", names={"t": token_slot(token)}))


def loc_text(loc: str) -> SafeText:
    """A location as typed text. A `Loc` is rebuilt segment by segment through the name rule, so
    a key withheld in its display text is withheld here too."""
    from decoy_engine.safe_output import SafeText

    from decoy._display import Loc

    raw = loc.raw if isinstance(loc, Loc) else (str(loc),)
    out: SafeText | None = None
    for seg in raw:
        if isinstance(seg, int):
            part = cast(
                "SafeText", SafeText.literal_template("[{n}]", counts={"n": count_slot(seg)})
            )
            glue = "{head}{tail}"
        elif seg == "*":
            part, glue = cast("SafeText", SafeText.const("[*]")), "{head}{tail}"
        else:
            part, glue = name_text(seg), "{head}.{tail}"
        if out is None:
            out = part
        elif glue == "{head}{tail}":
            out = cast(
                "SafeText",
                SafeText.literal_template("{head}{tail}", texts={"head": out, "tail": part}),
            )
        else:
            out = cast(
                "SafeText",
                SafeText.literal_template("{head}.{tail}", texts={"head": out, "tail": part}),
            )
    return out if out is not None else cast("SafeText", SafeText.const(""))


def coded(code: str, text: SafeText) -> SafeText:
    """`<code>: <text>`, the one spelling of a coded refusal line."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{code}: {text}", texts={"code": token_text("".join(code)), "text": text}
        ),
    )


def joined(parts: Sequence[SafeText]) -> SafeText:
    """`parts` joined with `, `. Every part is already typed text."""
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for part in parts:
        out = (
            part
            if out is None
            else cast(
                "SafeText",
                SafeText.literal_template("{head}, {tail}", texts={"head": out, "tail": part}),
            )
        )
    return out if out is not None else cast("SafeText", SafeText.const(""))


def _errno_reason(number: int) -> SafeText | None:
    """The OS wording of the common write errors, as fixed text; `None` for any other errno."""
    from decoy_engine.safe_output import SafeText

    table = {
        errno.ENOSPC: SafeText.const("No space left on device"),
        errno.EACCES: SafeText.const("Permission denied"),
        errno.EPERM: SafeText.const("Operation not permitted"),
        errno.EEXIST: SafeText.const("File exists"),
        errno.ENOENT: SafeText.const("No such file or directory"),
        errno.ENOTDIR: SafeText.const("Not a directory"),
        errno.EISDIR: SafeText.const("Is a directory"),
        errno.EROFS: SafeText.const("Read-only file system"),
        errno.ENAMETOOLONG: SafeText.const("File name too long"),
        errno.EMFILE: SafeText.const("Too many open files"),
        errno.EIO: SafeText.const("Input/output error"),
        getattr(errno, "EDQUOT", -1): SafeText.const("Disk quota exceeded"),
    }
    return cast("SafeText | None", table.get(number))


def atomic_write_text(code: str, number: int | None) -> SafeText:
    """The text of an `AtomicWriteError`: its code, plus the OS reason when there is one.

    `_atomic.describe` keeps its `str` result for its other callers. The reason comes from a
    short table of fixed words for the common errno values; a rare errno shows its number.
    """
    from decoy_engine.safe_output import SafeText

    shown = token_text(code)
    if not number:
        return shown
    reason = _errno_reason(number)
    if reason is not None:
        return cast(
            "SafeText",
            SafeText.literal_template("{code} ({reason})", texts={"code": shown, "reason": reason}),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{code} (errno {number})", texts={"code": shown}, counts={"number": count_slot(number)}
        ),
    )


# --- CLI errors that carry the text they were raised with --------------------------------------

_FIELD = "_safe_message"


def store_text(exc: BaseException, text: object, *, site: str | None = None) -> None:
    """Keep `text` on `exc` when it is an exact `SafeText`.

    Anything else is a sink miss: strict checks raise `SinkMissError`, production logs once and
    stores nothing, so the error shows its label and never the text it was given.
    """
    from decoy_engine.safe_output import SafeText

    kept = None
    if type(text) is SafeText:
        kept = text
    else:
        record_sink_miss(site or type(exc).__name__)
    exc.__dict__[_FIELD] = kept


def carries_message(exc: BaseException) -> bool:
    """True for an error built to carry typed text, whether or not the text was kept."""
    return _FIELD in getattr(exc, "__dict__", {})


def message_of(exc: BaseException) -> SafeText | None:
    """The typed text `exc` was raised with, else `None`.

    Reads the stored field only: never `str(exc)`, `args` or `.message`, and never the engine's
    renderer, so a canary planted in those cannot come back out.
    """
    from decoy_engine.safe_output import SafeText

    value = getattr(exc, "__dict__", {}).get(_FIELD)
    return value if type(value) is SafeText else None


class SafeMessageError(Exception):
    """Base of a CLI error whose text is typed. `str(exc)` and `args` read as the text does."""

    def __init__(self, text: object, *, site: str | None = None) -> None:
        store_text(self, text, site=site)
        kept = message_of(self)
        super().__init__(*(() if kept is None else (str(kept),)))
