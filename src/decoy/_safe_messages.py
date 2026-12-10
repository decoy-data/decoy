"""The one check every text sink calls before it prints or sends error text.

`checked` lets an exact `SafeText` through. Anything else (`WITHHELD`, a plain `str`, `None`) is
a sink miss: under the engine's strict switch it raises `SinkMissError`, in production it logs one
value-free warning per site and exception type and returns a fixed label. `checked_or_legacy_str`
also lets an exact plain `str` through, for commands not yet typed. The engine loads on first use,
never at import.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import class_label

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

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

    name = class_label(type(exc)) if type(exc).__module__.split(".")[0] == "decoy" else None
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
