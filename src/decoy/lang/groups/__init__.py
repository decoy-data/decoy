"""Coherent groups and the `keep` option of an address group.

`{city, state, zip} : faker(composite_city_state_zip, keep: [state])` is one statement in the
language and, in the engine config, one entry per column: the masked members carry the call and
`coherent_with`, and each kept column is a plain `passthrough` entry outside `coherent_with`.
Lowering, conversion, the scaffold's mark count and `compile --explain` all read the group through
this module, so they cannot disagree on who is in a group."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from decoy.lang import _ast as nodes
from decoy.lang._codes import CONVERT_DIFFERS
from decoy.lang._errors import ConvertError
from decoy.lang._links import KEEP_STRATEGY, is_kept_column

KEEP_OPTION = "keep"
# For each provider, the group roles `keep` may leave as they are. The role names are the column
# names the provider's group is made of. A provider not listed has no `keep` form: its `keep`
# option stays a plain option, exactly as it lowered before.
KEEP_ROLES: dict[str, frozenset[str]] = {
    "composite_city_state_zip": frozenset({"state"}),
    "composite_address": frozenset({"state"}),
}
_KEPT_FIELDS = frozenset({"name", "strategy", "dtype"})


# --- lowering ----------------------------------------------------------------------------------


def group_provider(call: nodes.Call) -> nodes.Value | None:
    """The node that names a group's provider: its plain value, else its `provider:` option.

    The one place that reads either spelling. Column emission and every group decision take the
    provider from here, so the two spellings cannot lower differently."""
    if call.positional:
        return call.positional[0]
    named = [o.value for o in call.options if o.key.text == "provider"]
    return named[0] if named else None


def keep_roles(provider: object) -> frozenset[str]:
    """The group roles `keep` may keep for this provider; empty when it has no `keep` form."""
    return KEEP_ROLES.get(provider, frozenset()) if isinstance(provider, str) else frozenset()


def keep_split(
    members: Sequence[nodes.Name], call: nodes.Call
) -> tuple[frozenset[str], tuple[nodes.Value, ...]]:
    """The members a group's `keep: [...]` keeps, and the entries that cannot be kept.

    A kept entry is a member of the group that is one of the provider's keep roles. Any other
    entry, including one that is not a plain name (a list or a map), is refused at its span. A
    provider with no keep roles leaves the option alone."""
    provider = group_provider(call)
    roles = keep_roles(provider.value if provider is not None else None)
    if not roles:
        return frozenset(), ()
    listed: tuple[nodes.Value, ...] = ()
    for option in call.options:
        if option.key.text == KEEP_OPTION and isinstance(option.value.value, tuple):
            listed = option.value.value
    names = {member.text for member in members}
    named = [
        (item, isinstance(item.value, str) and item.value in names and item.value in roles)
        for item in listed
    ]
    kept = {item.value for item, found in named if found}
    return frozenset(kept), tuple(item for item, found in named if not found)


def lowered_member(
    entry: dict[str, Any], name: str, members: Sequence[str], kept: frozenset[str]
) -> dict[str, Any]:
    """The engine entry for one member of a group statement.

    A kept member becomes a `passthrough` entry that keeps only the group's declared `dtype`. A
    masked member lists the other masked members in `coherent_with`."""
    if name in kept:
        dtype = {"dtype": entry["dtype"]} if "dtype" in entry else {}
        return {"name": name, "strategy": KEEP_STRATEGY, **dtype}
    entry["coherent_with"] = [m for m in members if m != name and m not in kept]
    return entry


# --- conversion --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Group:
    """One coherent group of a table's columns: every member in print order, and which of them
    are kept. This is the record of what lowering decided, read back from the config."""

    members: tuple[str, ...]
    kept: tuple[str, ...]


def _keep_roles_listed(column: Mapping[str, Any], by_name: Mapping[str, int]) -> list[str]:
    """The names in a column's `keep` list that are keep roles of its provider and exist."""
    config = column.get("provider_config")
    names = config.get(KEEP_OPTION) if isinstance(config, Mapping) else None
    if not isinstance(names, list):
        return []
    roles = keep_roles(column.get("provider"))
    return [n for n in names if isinstance(n, str) and n in roles and n in by_name]


def group_heads(
    columns: Sequence[Mapping[str, Any]], path: str = ""
) -> tuple[dict[str, Group], set[str]]:
    """Each coherent group of a table's columns, and the columns that sit inside one.

    The head is the first masked member in table order. Its group is the head, then its
    `coherent_with` in the order the config lists them. A group that keeps columns prints in table
    order with the kept columns among the others, since that is the order lowering reads back. A
    column is kept only when it is a keep role of the head's provider and a plain `passthrough`
    entry.

    Checks the group the way conversion needs it, so a refusal comes before any text is printed:
    a kept role must be a plain `passthrough` column, and every member must declare the head's
    `dtype` (lowering gives one `dtype` to the whole group). With `path` set, the refusal is
    `ConvertError(CONVERT_DIFFERS)` at the offending column."""
    by_name = {column["name"]: i for i, column in enumerate(columns)}
    heads: dict[str, Group] = {}
    inside: set[str] = set()
    for column in columns:
        name = column["name"]
        if name in inside or not column.get("coherent_with"):
            continue
        listed = _keep_roles_listed(column, by_name)
        kept = [n for n in listed if is_kept_column(columns[by_name[n]])]
        members = [name, *column["coherent_with"]]
        if kept:
            wanted = {*members, *kept}
            members = [c["name"] for c in columns if c["name"] in wanted]
        heads[name] = Group(tuple(members), tuple(n for n in members if n in kept))
        inside.update(members)
        if path:
            _check_group(columns, by_name, column, members, listed, path)
    return heads, inside


def _check_group(
    columns: Sequence[Mapping[str, Any]],
    by_name: Mapping[str, int],
    head: Mapping[str, Any],
    members: Sequence[str],
    kept: Sequence[str],
    path: str,
) -> None:
    for name in kept:
        entry = columns[by_name[name]]
        if not set(entry) <= _KEPT_FIELDS or not is_kept_column(entry):
            raise ConvertError(CONVERT_DIFFERS, f"{path}.columns[{by_name[name]}]")
    for name in sorted(members, key=lambda m: by_name.get(m, -1)):
        if name in by_name and columns[by_name[name]].get("dtype") != head.get("dtype"):
            raise ConvertError(CONVERT_DIFFERS, f"{path}.columns[{by_name[name]}].dtype")


__all__ = ["Group", "group_heads", "group_provider", "keep_roles", "keep_split", "lowered_member"]
