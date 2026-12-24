"""What a column's `keep` option means, for `compile --explain`.

Two strategies spell it the same way. An address group's `keep: [state]` names columns that stay
as they are. The `keep` of `truncate` is `head` or `tail`: which end of the value stays.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

_GROUP = (
    "the named columns are preserved: they pass through unchanged and the masked members of the "
    "group are drawn to agree with them"
)
_TRUNCATE = "retains part of the input value: its first or last characters"


def keep_note(column: Mapping[str, Any], show: Callable[[str], str] = str) -> dict[str, Any] | None:
    """The `keep` of one validated column as `{"names", "meaning"}`, or None when it has none.

    `names` holds the option's words or column names through `show`, the display rule."""
    config = column.get("provider_config")
    if not isinstance(config, Mapping) or "keep" not in config:
        return None
    value = config["keep"]
    names = [show(str(n)) for n in (value if isinstance(value, list) else [value])]
    return {
        "names": names,
        "meaning": _TRUNCATE if column.get("strategy") == "truncate" else _GROUP,
    }
