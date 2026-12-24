"""Coherent groups and the `keep` option of an address group.

`{city, state, zip} : faker(composite_city_state_zip, keep: [state])` is one statement in the
language and, in the engine config, one entry per column: the masked members carry the call and
`coherent_with`, and each kept column is a plain `passthrough` entry outside `coherent_with`.
Lowering, conversion, the scaffold's mark count and `compile --explain` all read the group through
this module, so they cannot disagree on who is in a group.

The `keep` of an address group names columns that stay as they are. The `keep` of `truncate` is a
word (`head` or `tail`) that says which end of the value stays. `keep_note` tells them apart.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from decoy.lang import _ast as nodes
from decoy.lang._codes import CONVERT_DIFFERS
from decoy.lang._errors import ConvertError

KEEP_OPTION = "keep"
KEPT_STRATEGY = "passthrough"
_KEPT_FIELDS = frozenset({"name", "strategy", "dtype"})

_GROUP_MEANING = (
    "the named columns are preserved: they pass through unchanged and the masked members of the "
    "group are drawn to agree with them"
)
_TRUNCATE_MEANING = "retains part of the input value: its first or last characters"


# --- lowering ----------------------------------------------------------------------------------


def keep_split(
    members: Sequence[nodes.Name], call: nodes.Call
) -> tuple[frozenset[str], tuple[nodes.Value, ...]]:
    """The members a group's `keep: [...]` keeps, and the entries that name no member."""
    listed: tuple[nodes.Value, ...] = ()
    for option in call.options:
        if option.key.text == KEEP_OPTION and isinstance(option.value.value, tuple):
            listed = option.value.value
    names = {member.text for member in members}
    kept = {item.value for item in listed if isinstance(item.value, str) and item.value in names}
    unknown = tuple(item for item in listed if item.value not in names)
    return frozenset(kept), unknown


def lowered_member(
    entry: dict[str, Any], name: str, members: Sequence[str], kept: frozenset[str]
) -> dict[str, Any]:
    """The engine entry for one member of a group statement.

    A kept member becomes a `passthrough` entry that keeps only the group's declared `dtype`. A
    masked member lists the other masked members in `coherent_with`."""
    if name in kept:
        dtype = {"dtype": entry["dtype"]} if "dtype" in entry else {}
        return {"name": name, "strategy": KEPT_STRATEGY, **dtype}
    entry["coherent_with"] = [m for m in members if m != name and m not in kept]
    return entry


# --- conversion --------------------------------------------------------------------------------


def _kept_names(column: Mapping[str, Any]) -> list[str]:
    config = column.get("provider_config")
    names = config.get(KEEP_OPTION) if isinstance(config, Mapping) else None
    if isinstance(names, list) and all(isinstance(n, str) for n in names):
        return list(names)
    return []


def group_heads(
    columns: Sequence[Mapping[str, Any]], path: str = ""
) -> tuple[dict[str, tuple[str, ...]], set[str]]:
    """Each coherent group of a table's columns, and the columns that sit inside one.

    The head is the first masked member in table order. Its group is the head, then its
    `coherent_with` in the order the config lists them. A group that keeps columns prints in table
    order with the kept columns among the others, since that is the order lowering reads back.

    Checks the group the way conversion needs it, so a refusal comes before any text is printed:
    a kept name must be a plain `passthrough` column, and every member must declare the head's
    `dtype` (lowering gives one `dtype` to the whole group). With `path` set, the refusal is
    `ConvertError(CONVERT_DIFFERS)` at the offending column."""
    by_name = {column["name"]: i for i, column in enumerate(columns)}
    heads: dict[str, tuple[str, ...]] = {}
    inside: set[str] = set()
    for column in columns:
        name = column["name"]
        if name in inside or not column.get("coherent_with"):
            continue
        kept = [n for n in _kept_names(column) if n in by_name]
        members = [name, *column["coherent_with"]]
        if kept:
            wanted = {*members, *kept}
            members = [c["name"] for c in columns if c["name"] in wanted]
        heads[name] = tuple(members)
        inside.update(members)
        if path:
            _check_group(columns, by_name, column, members, kept, path)
    return heads, inside


def _check_group(
    columns: Sequence[Mapping[str, Any]],
    by_name: Mapping[str, int],
    head: Mapping[str, Any],
    members: Sequence[str],
    kept: Sequence[str],
    path: str,
) -> None:
    head_at = by_name[head["name"]]
    for listed in _kept_names(head):
        if listed not in by_name:
            raise ConvertError(CONVERT_DIFFERS, f"{path}.columns[{head_at}].provider_config.keep")
    for name in kept:
        entry = columns[by_name[name]]
        if not set(entry) <= _KEPT_FIELDS or entry.get("strategy") != KEPT_STRATEGY:
            raise ConvertError(CONVERT_DIFFERS, f"{path}.columns[{by_name[name]}]")
    for name in sorted(members, key=lambda m: by_name.get(m, -1)):
        if name in by_name and columns[by_name[name]].get("dtype") != head.get("dtype"):
            raise ConvertError(CONVERT_DIFFERS, f"{path}.columns[{by_name[name]}].dtype")


# --- explain -----------------------------------------------------------------------------------


def keep_note(column: Mapping[str, Any], show: Callable[[str], str] = str) -> dict[str, Any] | None:
    """What a column's `keep` option does, or None when it has none.

    `names` holds the option's words or column names through `show`, the display rule."""
    config = column.get("provider_config")
    if not isinstance(config, Mapping) or KEEP_OPTION not in config:
        return None
    value = config[KEEP_OPTION]
    names = [show(str(n)) for n in (value if isinstance(value, list) else [value])]
    meaning = _TRUNCATE_MEANING if column.get("strategy") == "truncate" else _GROUP_MEANING
    return {"names": names, "meaning": meaning}


__all__ = ["group_heads", "keep_note", "keep_split", "lowered_member"]
