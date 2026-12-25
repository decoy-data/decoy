"""Coherent groups and the `keep` option of an address group.

`{city, state, zip} : faker(composite_city_state_zip, keep: [state])` is one statement in the
language and, in the engine config, one entry per column: the masked members carry the call and
`coherent_with`, and each kept column is a plain `passthrough` entry outside `coherent_with`.
Lowering, conversion, the scaffold's mark count and `compile --explain` all read the group through
this module, so they cannot disagree on who is in a group."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

from decoy.lang import _ast as nodes
from decoy.lang._codes import CONVERT_DIFFERS
from decoy.lang._errors import ConvertError
from decoy.lang._links import KEEP_STRATEGY, is_kept_column

KEEP_OPTION = "keep"


@cache
def _engine_keep_roles() -> dict[str, frozenset[str]]:
    """For each provider, the group roles `keep` may leave as they are, read from the engine.

    The engine owns the rule (`keep_roles` on its composite descriptors); reading it there means a
    provider that gains a keep role needs no CLI edit. A provider with none has no `keep` form:
    its `keep` option stays a plain option, exactly as it lowered before."""
    from decoy_engine.generation.composite import COMPOSITES

    return {n: frozenset(d.keep_roles) for n, d in COMPOSITES.items() if d.keep_roles}


_KEPT_FIELDS = frozenset({"name", "strategy", "dtype"})


# --- lowering ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class BoundProvider:
    """The node that names a group's provider, and whether it was written as `provider: name`."""

    node: nodes.Value
    named: bool


def group_provider(call: nodes.Call) -> BoundProvider | None:
    """The provider a call names: its plain value, else its first `provider:` option.

    The one place that reads either spelling. Column emission and every group decision take the
    provider from here, so the two spellings cannot lower differently."""
    if call.positional:
        return BoundProvider(call.positional[0], named=False)
    named = [o.value for o in call.options if o.key.text == "provider"]
    return BoundProvider(named[0], named=True) if named else None


def keep_roles(provider: object) -> frozenset[str]:
    """The group roles `keep` may keep for this provider; empty when it has no `keep` form."""
    return (
        _engine_keep_roles().get(provider, frozenset())
        if isinstance(provider, str)
        else frozenset()
    )


def decide_keep(
    provider: object,
    listed: Sequence[object],
    candidates: Collection[str],
    masked: Collection[str] = (),
    is_kept: Callable[[str], bool] = lambda _name: True,
) -> list[bool]:
    """For each entry of a `keep` list, whether it is a kept role.

    The one rule, used by lowering and by the reader of a finished config. An entry is kept when
    it is a plain name, a keep role of the provider (`keep_roles`), one of the group's
    `candidates`, not one of the `masked` peers, and `is_kept` agrees (the column is a
    passthrough entry). Callers collect these inputs; none of them decides anything."""
    roles = keep_roles(provider)
    return [
        isinstance(item, str)
        and item in roles
        and item in candidates
        and item not in masked
        and is_kept(item)
        for item in listed
    ]


def keep_split(
    members: Sequence[nodes.Name], call: nodes.Call
) -> tuple[frozenset[str], tuple[nodes.Value, ...]]:
    """The members a group's `keep: [...]` keeps, and the entries that cannot be kept.

    Any entry that is not kept, including one that is not a plain name (a list or a map), is
    refused at its span. A provider with no keep roles leaves the option alone."""
    bound = group_provider(call)
    provider = bound.node.value if bound is not None else None
    if not keep_roles(provider):
        return frozenset(), ()
    listed: tuple[nodes.Value, ...] = ()
    for option in call.options:
        if option.key.text == KEEP_OPTION and isinstance(option.value.value, tuple):
            listed = option.value.value
    verdicts = decide_keep(provider, [item.value for item in listed], {m.text for m in members})
    kept = {
        v
        for item, ok in zip(listed, verdicts, strict=True)
        if ok and isinstance(v := item.value, str)
    }
    unknown = tuple(item for item, ok in zip(listed, verdicts, strict=True) if not ok)
    return frozenset(kept), unknown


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


def _keep_list(column: Mapping[str, Any]) -> list[object]:
    config = column.get("provider_config")
    names = config.get(KEEP_OPTION) if isinstance(config, Mapping) else None
    return names if isinstance(names, list) else []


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
        members = [name, *column["coherent_with"]]
        listed = _keep_list(column)
        inputs = (column.get("provider"), listed, by_name, set(members))
        asked = [
            n
            for n, ok in zip(listed, decide_keep(*inputs), strict=True)
            if ok and isinstance(n, str)
        ]
        verdicts = decide_keep(*inputs, lambda n: is_kept_column(columns[by_name[n]]))
        kept = [n for n, ok in zip(listed, verdicts, strict=True) if ok]
        if kept:
            wanted = {*members, *kept}
            members = [c["name"] for c in columns if c["name"] in wanted]
        heads[name] = Group(tuple(members), tuple(n for n in members if n in kept))
        inside.update(members)
        if path:
            _check_group(columns, by_name, column, members, asked, path)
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


__all__ = [
    "BoundProvider",
    "Group",
    "decide_keep",
    "group_heads",
    "group_provider",
    "keep_roles",
    "keep_split",
    "lowered_member",
]
