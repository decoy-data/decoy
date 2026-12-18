"""The one check every text sink calls before it prints or sends error text.

`checked` lets an exact `SafeText` through. Anything else (`WITHHELD`, a plain `str`, `None`) is
a sink miss: under the engine's strict switch it raises `SinkMissError`, in production it logs one
value-free warning per site and exception type and returns a fixed label. `checked_or_legacy_str`
also lets an exact plain `str` through, for commands not yet typed. The engine loads on first use,
never at import.

Old plain text carries a marker. `legacy_text` is the one place that mints `LegacyText`, so each
place that still builds plain error text is named in source and counted by
`tests/sentry/cli_text/sink_text`. `DECOY_TEST_STRICT_PLAIN_TEXT` is internal and test-only: when
set, a refusal with plain text becomes a crash. A marked string passes every sink check as before.
"""

from __future__ import annotations

import errno
import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar, cast, final, overload

from decoy._env_flags import safe_env_flag
from decoy._safe_slots import (
    class_label,
    count_slot,
    is_decoy_class,
    name_slot,
    path_slot,
    token_slot,
)

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText as SafeText

_LOG = logging.getLogger(__name__)
_T = TypeVar("_T")
_warned: set[tuple[str, str]] = set()


_KEY = object()
STRICT_PLAIN_TEXT = "DECOY_TEST_STRICT_PLAIN_TEXT"


class _Marked(str):
    """Base of a marker string: built only through its minting function, rebuilt on copy."""

    __slots__ = ()

    def __new__(cls, value: str, key: object = None) -> _Marked:
        if key is not _KEY:
            raise TypeError("build a marked string with its minting function")
        return super().__new__(cls, value)

    def __reduce__(self) -> tuple[Callable[[str], str], tuple[str]]:
        # copy, deepcopy, pickle and dataclasses.asdict rebuild through the one mint
        return (legacy_text, (str(self),))


@final
class FallbackText(_Marked):
    """Fixed engine-free error text, written as a literal. Only `fallback_text` builds one.

    Unlike `LegacyText` it is permanent: it is how an error still says something when the engine
    cannot load. Every sink check passes it."""

    __slots__ = ()

    def __reduce__(self) -> tuple[Callable[[str], str], tuple[str]]:
        return (fallback_text, (str(self),))


@final
class LegacyText(_Marked):
    """Plain error text that a command has not typed yet. Only `legacy_text` builds one."""

    __slots__ = ()


@overload
def legacy_text(value: str) -> LegacyText: ...
@overload
def legacy_text(value: SafeText) -> SafeText: ...
def legacy_text(value: str | SafeText) -> LegacyText | SafeText:
    """Mark `value` as old plain text. An exact `str` becomes `LegacyText`; a `LegacyText` or an
    exact `SafeText` is returned as it is; anything else is a `TypeError`."""
    kind = type(value)
    if kind is str:
        return LegacyText(value, _KEY)
    if kind is LegacyText:
        return value
    if kind is FallbackText:
        return LegacyText(str(value), _KEY)
    from decoy_engine.safe_output import SafeText

    if kind is SafeText:
        return value
    raise TypeError("legacy_text takes a str")


def fallback_text(value: str) -> FallbackText:
    """Mint fixed engine-free text. Pass a string literal: the scanner rejects any other argument.
    An exact `FallbackText` is returned as it is; anything else is a `TypeError`. Imports no engine."""
    kind = type(value)
    if kind is str:
        return FallbackText(value, _KEY)
    if kind is FallbackText:
        return value
    raise TypeError("fallback_text takes a str")


def is_legacy(value: object) -> bool:
    """True for old plain text: an exact `str` or a `LegacyText`. The one exact-type test."""
    return type(value) in (str, LegacyText)


def _strict_plain_text() -> bool:
    """The test switch, read at call time so a child interpreter inherits it."""
    return safe_env_flag(STRICT_PLAIN_TEXT, default=False, unknown=False)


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


def checked_for_sink(
    value: object, *, site: str, exc: BaseException | None = None
) -> SafeText | FallbackText:
    """Like `checked`, but an exact `FallbackText` passes too, without loading the engine.

    For a sink that must still write when the engine is down (the crash writer): a fixed
    engine-free sentence is as safe as typed text. Plain `str` and `LegacyText` are sink misses;
    with the test switch on, an exact plain `str` is a `SinkMissError`, as at `checked_or_legacy_str`."""
    kind = type(value)
    if kind is FallbackText:
        return value
    if kind is str and _strict_plain_text():
        raise SinkMissError(site)
    return checked(value, site=site, exc=exc)


def checked_or_legacy_str(
    value: object, *, site: str, exc: BaseException | None = None
) -> SafeText | str:
    """Like `checked`, but old text passes unchanged.

    A `LegacyText` always passes. An exact plain `str` passes too, unless the test switch is on:
    then it is a sink miss (`SinkMissError`), so a test finds the producer that skipped its mint."""
    kind = type(value)
    if kind is LegacyText or kind is FallbackText:
        return cast("LegacyText | FallbackText", value)
    if kind is str:
        if _strict_plain_text():
            raise SinkMissError(site)
        return cast(str, value)
    return checked(value, site=site, exc=exc)


def checked_fallback(value: object, *, site: str) -> FallbackText | LegacyText | str:
    """The one check of a fallback sentence, run where it enters an error.

    An exact plain `str` comes first: with the test switch on it is a `SinkMissError`, else it is
    returned as it is (until the plain arm goes). An exact `FallbackText` or `LegacyText` passes.
    Anything else is a `TypeError`. `is_legacy` is not used: it is true for a plain `str`."""
    kind = type(value)
    if kind is str:
        if _strict_plain_text():
            raise SinkMissError(site)
        return cast(str, value)
    if kind is FallbackText or kind is LegacyText:
        return cast("FallbackText | LegacyText", value)
    raise TypeError("a fallback is built with fallback_text")


def render(text: SafeText | str) -> str:
    """The plain text. Call it only inside a sink, after the check."""
    return str(text)


def name_text(name: str) -> SafeText:
    """One table or column name as typed text (`<withheld>` when the name rule refuses it)."""
    from decoy_engine.safe_output import WITHHELD, SafeText

    slot = name_slot(name)
    if slot is WITHHELD:
        # A literal template refuses a withheld slot under strict checks; the refusal is the
        # display rule working, so it shows as fixed text (the same word `_target_text` uses).
        return cast("SafeText", SafeText.const("<withheld>"))
    return cast("SafeText", SafeText.literal_template("{name}", names={"name": slot}))


def path_text(path: str | os.PathLike[str]) -> SafeText | None:
    """A local path an operand named, as typed text; `None` when the path rule refuses it.

    The refusal (a bracket, a URL with credentials) is the rule working, so it gives `None` in
    production and under strict checks alike. A caller then writes its own fixed line with no
    path. The catch covers the one mint only."""
    from decoy_engine.safe_output import WITHHELD, SafeText

    try:
        slot = path_slot(path)
    except TypeError:  # the strict switch raises where production withholds
        return None
    if slot is WITHHELD:
        return None
    return cast("SafeText", SafeText.literal_template("{where}", paths={"where": slot}))


def file_name_text(path: str | os.PathLike[str]) -> SafeText | None:
    """The base name of a file operand as typed text; `None` when the operand is not a local path.

    The whole operand goes through the path rule first. A spelling the rule refuses (a `//host/...`
    share, a URL, a bracket) shows no name at all: a base name cut from it is a bare token the
    rule never saw. The one check behind every renderer that names a manifest or report file."""
    if path_text(path) is None:
        return None
    return path_text(Path(os.fspath(path)).name)


def token_text(token: str) -> SafeText:
    """One closed-vocabulary word (a reason code, a version) as typed text."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.literal_template("{t}", names={"t": token_slot(token)}))


def loc_text(loc: str) -> SafeText:
    """A location as typed text. A `Loc` is rebuilt segment by segment through the name rule, so
    a key withheld in its display text is withheld here too."""
    from decoy_engine.safe_output import SafeText

    from decoy._display import Loc, loc_parts

    raw = loc.raw if isinstance(loc, Loc) else (str(loc),)
    out: SafeText | None = None
    for kind, word in loc_parts(raw):
        if kind == "index":
            part = cast(
                "SafeText", SafeText.literal_template("[{n}]", counts={"n": count_slot(int(word))})
            )
            glue = "{head}{tail}"
        elif kind == "star":
            part, glue = cast("SafeText", SafeText.const("[*]")), "{head}{tail}"
        elif kind == "namespace":
            part, glue = token_text(word), "{head}.{tail}"
        else:
            part, glue = name_text(word), "{head}.{tail}"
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


def _folded(parts: Sequence[SafeText], pair: Callable[[SafeText, SafeText], SafeText]) -> SafeText:
    """`parts` folded left to right with `pair`, which holds the one literal template."""
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for part in parts:
        out = part if out is None else pair(out, part)
    return out if out is not None else cast("SafeText", SafeText.const(""))


def joined(parts: Sequence[SafeText]) -> SafeText:
    """`parts` joined with `, `. Every part is already typed text."""
    from decoy_engine.safe_output import SafeText

    return _folded(
        parts,
        lambda head, tail: cast(
            "SafeText",
            SafeText.literal_template("{head}, {tail}", texts={"head": head, "tail": tail}),
        ),
    )


def joined_semicolon(parts: Sequence[SafeText]) -> SafeText:
    """`parts` joined with `; `. Every part is already typed text."""
    from decoy_engine.safe_output import SafeText

    return _folded(
        parts,
        lambda head, tail: cast(
            "SafeText",
            SafeText.literal_template("{head}; {tail}", texts={"head": head, "tail": tail}),
        ),
    )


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
_BUILDER = "_safe_builder"
_FALLBACK = "_safe_fallback"
_DEFAULT_FALLBACK = fallback_text("Operation failed.")
# What a missing, broken or partly installed engine can raise at import or when text is rendered:
# a missing module, an OSError from a native dependency, a truncated module (SyntaxError), a bad
# build, a missing table key. The set `record_sink_miss` guards, plus SyntaxError.
_TEXT_FAILURES = (
    AttributeError,
    ImportError,
    LookupError,
    OSError,
    RuntimeError,
    SyntaxError,
    TypeError,
    ValueError,
)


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
    fields = getattr(exc, "__dict__", {})
    return _FIELD in fields or _BUILDER in fields


def built_or_none(build: Callable[[], object]) -> SafeText | None:
    """`build()` when it gives an exact `SafeText`, else `None`.

    The one place engine availability is handled for text built at display time: any of `_TEXT_FAILURES`
    while the engine loads or renders the text (an `ImportError`, or an `OSError` from a native
    dependency) gives `None`, so the caller shows its fixed literal. Never the exception text."""
    try:
        from decoy_engine.safe_output import SafeText

        value = build()
    except _TEXT_FAILURES:
        return None
    return cast("SafeText", value) if type(value) is SafeText else None


def store_builder(
    exc: BaseException, builder: Callable[[], object], fallback: FallbackText | LegacyText | str
) -> None:
    """Keep a zero-argument text builder on `exc`, run when the text is first shown.

    `fallback` is the one fixed engine-free sentence shown when the builder cannot run."""
    exc.__dict__[_BUILDER] = builder
    exc.__dict__[_FALLBACK] = checked_fallback(fallback, site="store_builder")


def fallback_of(exc: BaseException) -> FallbackText | LegacyText | str | None:
    """The fixed engine-free sentence `exc` was raised with, else `None`."""
    value = getattr(exc, "__dict__", {}).get(_FALLBACK)
    return value if type(value) is FallbackText or is_legacy(value) else None


def engine_text_or(build: Callable[[], _T], fixed: _T) -> _T:
    """`build()`, or `fixed` when the engine cannot load or render (any of `_TEXT_FAILURES`).

    For a sink that must still write when the engine is down, such as the usage boundary."""
    try:
        return build()
    except _TEXT_FAILURES:
        return fixed


def message_of(exc: BaseException) -> SafeText | None:
    """The typed text `exc` was raised with, else `None`.

    Reads the stored field, or builds a lazy error's text on first use: never `str(exc)`, `args`
    or `.message`, and never the engine's renderer, so a canary planted in those cannot come back
    out. `None` also when the engine cannot load."""
    fields = getattr(exc, "__dict__", {})
    value = built_or_none(lambda: fields.get(_FIELD))
    if value is None and _BUILDER in fields:
        value = built_or_none(fields[_BUILDER])
        if value is not None:
            fields[_FIELD] = value
    return value


def text_of(exc: BaseException) -> SafeText:
    """The typed text `exc` was raised with, else its closed class label. A sink reads this."""
    return message_of(exc) or label_of(exc)


class SafeMessageError(Exception):
    """Base of a CLI error whose text is typed. `str(exc)` and `args` read as the text does.

    `text` is an exact `SafeText`, or a zero-argument builder of one. A builder runs when the
    text is first shown, never in `__init__`, so the error can be raised (and its usage JSON
    written) on an install where the engine cannot load. `shown` is the typed text, or the one
    fixed `fallback` literal when it cannot be built. No subclass assigns `shown` or loads the
    engine in its own `__init__` (`tests/sentry/cli_text/test_safe_message_error_shape.py`)."""

    def __init__(
        self,
        text: object,
        *,
        site: str | None = None,
        fallback: FallbackText | LegacyText | str = _DEFAULT_FALLBACK,
    ) -> None:
        fallback = checked_fallback(fallback, site="SafeMessageError.fallback")
        if callable(text):
            store_builder(self, text, fallback)
            super().__init__(fallback)
            return
        store_text(self, text, site=site)
        kept = message_of(self)
        super().__init__(*(() if kept is None else (str(kept),)))

    @property
    def shown(self) -> SafeText | FallbackText | LegacyText | str:
        """The typed text, or the fixed fallback literal."""
        return message_of(self) or self.__dict__.get(_FALLBACK, _DEFAULT_FALLBACK)

    def __str__(self) -> str:
        if _BUILDER in self.__dict__:
            return str(self.shown)
        return super().__str__()


class FixedMessageError(SafeMessageError):
    """A CLI error raised with one fixed sentence (`fallback_text`, a literal) and no typed form.

    The run prints that sentence for it; nothing reads it back from `args`."""

    def __init__(self, sentence: FallbackText) -> None:
        if type(sentence) is str:
            raise TypeError("build the sentence with fallback_text")
        super().__init__(lambda: None, fallback=sentence)
