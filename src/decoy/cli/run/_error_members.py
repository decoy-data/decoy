"""The typed members of a `decoy run` error object.

`emit_error` takes only typed context: a plain string, a key from a plain `dict` or a `Loc` is a
sink miss. The run's members are built here from the run's own producers (the publication
ledger, the pre-scan verdict, the validator report, the reason record, the notify results). Every
string in them goes through the display rule one value at a time (a name) or the path rule (a
path), so a word that fails either shows as `<withheld>`. Nothing here decides by looking at
text where it came from: the origin is the producer, and the rule is the slot's.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy._safe_messages import name_text, path_text, token_text
from decoy.ui.output import ErrorContext, closed_context

_PATH_KEYS = frozenset({"path", "output_dir", "report", "report_path"})
# Closed vocabularies: the engine's reason fields, the check names and the layer words.
_TOKEN_KEYS = frozenset(
    {"code", "namespace", "family", "layer", "severity", "status", "category", "kind", "check"}
)


def typed(value: object, *, key: str = "") -> object:
    """`value` with every string typed: a path under a path key, a name elsewhere.

    Numbers, booleans and `None` are kept. A mapping becomes an `ErrorContext` of its
    identifier-shaped keys. A path the path rule refuses becomes `None`.
    """
    from decoy_engine.safe_output import FallbackText, SafeText

    if value is None or isinstance(value, (bool, int, float, SafeText, FallbackText, ErrorContext)):
        return value  # already typed, or not text
    if isinstance(value, str):
        if key in _PATH_KEYS:
            return path_text(value)
        if key in _TOKEN_KEYS:
            return token_text(value)
        return name_text(value)
    if isinstance(value, Mapping):
        return closed_context({k: typed(v, key=str(k)) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return [typed(v, key=key) for v in value]
    return name_text(str(value))


def typed_members(members: Mapping[str, Any]) -> ErrorContext:
    """The members of one producer, typed (see `typed`)."""
    return closed_context({k: typed(v, key=k) for k, v in members.items()})
