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
    # A group note needs a masked member with peers. The group, and which of its columns are
    # kept, is the language's own record of it (`group_heads`); this module decides nothing.
    if not isinstance(value, list) or not column.get("coherent_with"):
        return None
    from decoy.lang import group_heads

    heads, _ = group_heads(columns)
    for group in heads.values():
        if column.get("name") in group.members and column.get("name") not in group.kept:
            names = [show(n) for n in group.kept]
            return {"names": names, "meaning": _GROUP} if names else None
    return None
