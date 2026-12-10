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
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import class_label, count_slot, is_decoy_class, name_slot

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


def _errno_reason(number: int) -> SafeText | None:
    """The OS wording of the common write errors, as fixed text; `None` for any other errno."""
    from decoy_engine.safe_output import SafeText

    reason = None
    if number == errno.ENOSPC:
        reason = SafeText.const("No space left on device")
    elif number == errno.EACCES:
        reason = SafeText.const("Permission denied")
    elif number == errno.EPERM:
        reason = SafeText.const("Operation not permitted")
    elif number == errno.EEXIST:
        reason = SafeText.const("File exists")
    elif number == errno.ENOENT:
        reason = SafeText.const("No such file or directory")
    elif number == errno.ENOTDIR:
        reason = SafeText.const("Not a directory")
    elif number == errno.EISDIR:
        reason = SafeText.const("Is a directory")
    elif number == errno.EROFS:
        reason = SafeText.const("Read-only file system")
    elif number == errno.ENAMETOOLONG:
        reason = SafeText.const("File name too long")
    elif number == errno.EMFILE:
        reason = SafeText.const("Too many open files")
    elif number == errno.EIO:
        reason = SafeText.const("Input/output error")
    elif number == getattr(errno, "EDQUOT", None):
        reason = SafeText.const("Disk quota exceeded")
    return cast("SafeText | None", reason)


def atomic_write_text(code: str, number: int | None) -> SafeText:
    """The text of an `AtomicWriteError`: its code, plus the OS reason when there is one.

    `_atomic.describe` keeps its `str` result for its other callers. The reason comes from a
    short table of fixed words for the common errno values; a rare errno shows its number.
    """
    from decoy_engine.safe_output import SafeText

    shown = name_text(code)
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
