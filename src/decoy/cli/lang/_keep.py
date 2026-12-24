"""What a column's `keep` option means, for `compile --explain`.

Two strategies spell it the same way. An address group's `keep: [state]` names columns that stay
as they are. The `keep` of `truncate` is `head` or `tail`: which end of the value stays.

The note shows only what this module can verify: the names of columns that exist in the table as
`passthrough` entries, for a provider that supports the form, and the two fixed `truncate` words.
Any other `keep` value is config text of unknown content and is never repeated.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

_GROUP = (
    "the named columns are preserved: they pass through unchanged and the masked members of the "
    "group are drawn to agree with them"
)
_TRUNCATE = "retains part of the input value: its first or last characters"
_ENDS = ("head", "tail")


def keep_note(
    column: Mapping[str, Any],
    columns: Sequence[Mapping[str, Any]],
    show: Callable[[str], str] = str,
) -> dict[str, Any] | None:
    """The `keep` of one validated column as `{"names", "meaning"}`, or None.

    `columns` is the column's table; `show` is the display rule for a column name."""
    config = column.get("provider_config")
    value = config.get("keep") if isinstance(config, Mapping) else None
    if column.get("strategy") == "truncate":
        return {"names": [value], "meaning": _TRUNCATE} if value in _ENDS else None
    # A group note needs a masked member with peers; a lone passthrough column is no group.
    if not isinstance(value, list) or not column.get("coherent_with"):
        return None
    from decoy.lang import is_kept_column, keep_supported

    if is_kept_column(column) or not keep_supported(column.get("provider")):
        return None
    kept = {c.get("name") for c in columns if is_kept_column(c)}
    names = [show(n) for n in value if isinstance(n, str) and n in kept]
    return {"names": names, "meaning": _GROUP} if names else None
