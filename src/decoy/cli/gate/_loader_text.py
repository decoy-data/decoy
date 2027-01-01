"""What is wrong at one place of the job file, for the schema refusals.

The engine gives a code and a dotted location; its prose is never shown. The text here is built
from the schema (which keys a place takes, and of which kind) and from names the job declares.
A value from the job is never read into it: a typed key is shown only when the display rule
prints it, and only at a place whose keys the schema lists.
"""

from __future__ import annotations

import re
from difflib import get_close_matches
from functools import lru_cache
from typing import TYPE_CHECKING, Any, cast

from decoy._display import is_plain
from decoy._safe_slots import count_slot, name_refused, name_slot, token_slot

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

_PART = re.compile(r"\[(\d+)\]|([^.\[\]]+)")
_KINDS = ("array", "object", "string", "integer", "number", "boolean")


def loader_text(code: str, location: str, config: object) -> "SafeText | None":
    """The message for a schema refusal, or None when the catalog summary is all there is."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    parts: list[str | int] = [
        int(index) if index else word for index, word in _PART.findall(location)
    ]
    if code == str(reasons.plan.DECLARED_CAST_CONTRACT_INVALID):
        return _declared_type(parts, config)
    if not parts:
        return None
    if code == "extra_forbidden":
        return _unknown_key(parts, config)
    if code == "missing" and isinstance(parts[-1], str):
        return _typed(
            SafeText.literal_template(
                "Missing key `{key}`{place}.",
                names={"key": token_slot(parts[-1])},
                texts={"place": column_place(parts[:-1], config)},
            )
        )
    if code == "model_type" or code.endswith(("_type", "_parsing")):
        return _wrong_kind(parts, config)
    return None


def _unknown_key(parts: list[str | int], config: object) -> "SafeText | None":
    from decoy_engine.safe_output import SafeText

    allowed = _keys_at(parts[:-1])
    if not allowed:
        return None
    key = parts[-1]
    # The engine cuts a key it will not repeat, so the location then ends at the parent.
    cut = not isinstance(key, str) or key in allowed
    if cut or not is_plain(cast("str", key)) or name_refused(cast("str", key)):
        where = column_place(parts if cut else parts[:-1], config)
        return _typed(SafeText.literal_template("Unknown key{place}.", texts={"place": where}))
    where = column_place(parts[:-1], config)
    slot = name_slot(cast("str", key))
    near = get_close_matches(cast("str", key), sorted(allowed), n=1, cutoff=0.6)
    if not near:
        return _typed(
            SafeText.literal_template(
                "Unknown key `{key}`{place}.", names={"key": slot}, texts={"place": where}
            )
        )
    return _typed(
        SafeText.literal_template(
            "Unknown key `{key}`{place}. Did you mean `{near}`?",
            names={"key": slot, "near": token_slot(near[0])},
            texts={"place": where},
        )
    )


def _wrong_kind(parts: list[str | int], config: object) -> "SafeText | None":
    from decoy_engine.safe_output import SafeText

    entry = isinstance(parts[-1], int)
    named = parts[:-1] if entry else parts
    if not named or not isinstance(named[-1], str):
        return None
    slots = {"key": token_slot(named[-1])}
    where = {"place": column_place(named[:-1], config)}
    head = (
        SafeText.literal_template(
            "Wrong kind of value for one entry of `{key}`{place}.", names=slots, texts=where
        )
        if entry
        else SafeText.literal_template(
            "Wrong kind of value for `{key}`{place}.", names=slots, texts=where
        )
    )
    kinds = _kinds_at(parts)
    if not kinds:
        return _typed(head)
    first: dict[str, object] = {"head": head, "kind": _kind_text(kinds[0])}
    if len(kinds) == 1:
        return _typed(SafeText.literal_template("{head} It takes {kind}.", texts=first))
    first["other"] = _kind_text(kinds[1])
    return _typed(SafeText.literal_template("{head} It takes {kind} or {other}.", texts=first))


def _kind_text(kind: str) -> object:
    """The words for a schema type; the caller passes a key of `_KINDS`."""
    from decoy_engine.safe_output import SafeText

    if kind == "array":
        return SafeText.const("a list")
    if kind == "object":
        return SafeText.const("a mapping (keys with values)")
    if kind == "string":
        return SafeText.const("text")
    if kind == "integer":
        return SafeText.const("a whole number")
    if kind == "number":
        return SafeText.const("a number")
    return SafeText.const("true or false")


def _declared_type(parts: list[str | int], config: object) -> "SafeText | None":
    from decoy_engine.safe_output import SafeText

    ends = [i for i, part in enumerate(parts[:-1]) if part == "columns"]
    if not ends:
        return None
    parts = parts[: ends[0] + 2]
    column = _value_at(config, parts)
    if not isinstance(column, dict):
        return None
    where = {"place": column_place(parts, config)}
    logical = column.get("logical_type")
    if logical is None or column.get("parse_format") is not None:
        return _typed(
            SafeText.literal_template(
                "The declared type{place} does not allow one of its settings: `logical_type`, "
                "`parse_format`, `output_format` or `error_policy`.",
                texts=where,
            )
        )
    head = SafeText.literal_template(
        "`logical_type` and `parse_format` go together{place}.", texts=where
    )
    if logical == "integer":
        example = SafeText.const(" For `integer` add: `parse_format: {id: integer/ascii/v1}`")
    elif logical == "string":
        example = SafeText.const(" For `string` add: `parse_format: {id: string/exact/v1}`")
    else:
        return _typed(head)
    return _typed(
        SafeText.literal_template("{head}{example}", texts={"head": head, "example": example})
    )


def _value_at(config: object, parts: list[str | int]) -> object:
    node = config
    for part in parts:
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list) and isinstance(part, int) and part < len(node):
            node = node[part]
        else:
            return None
    return node


def _typed(text: object) -> "SafeText":
    return cast("SafeText", text)


def column_place(parts: list[str | int], config: object) -> "SafeText":
    """ " in table 't', column 'email'", " in relationship 1" or " at the top level", with the
    leading space. Empty for any other place: the finding's own location says it."""
    from decoy_engine.safe_output import SafeText

    if not parts:
        return _typed(SafeText.const(" at the top level"))
    index = parts[1] if len(parts) > 1 else None
    if not isinstance(index, int):
        return _typed(SafeText.const(""))
    if parts[0] == "relationships":
        counts = {"n": count_slot(index + 1)}
        return _typed(SafeText.literal_template(" in relationship {n}", counts=counts))
    if parts[0] != "tables":
        return _typed(SafeText.const(""))
    table = _table(parts[:2], config)
    if len(parts) > 3 and parts[2] == "columns" and isinstance(parts[3], int):
        texts = {"table": table, "column": _column(parts[:4], config)}
        return _typed(SafeText.literal_template("{table}{column}", texts=texts))
    return table


def _declared_name(parts: list[str | int], config: object) -> str | None:
    """The name of the entry at `parts` when the display rule prints it."""
    entry = _value_at(config, parts)
    name = entry.get("name") if isinstance(entry, dict) else None
    if isinstance(name, str) and is_plain(name) and not name_refused(name):
        return name
    return None


def _table(parts: list[str | int], config: object) -> "SafeText":
    from decoy_engine.safe_output import SafeText

    name = _declared_name(parts, config)
    if name is None:
        counts = {"n": count_slot(cast("int", parts[-1]) + 1)}
        return _typed(SafeText.literal_template(" in table {n}", counts=counts))
    return _typed(SafeText.literal_template(" in table '{n}'", names={"n": name_slot(name)}))


def _column(parts: list[str | int], config: object) -> "SafeText":
    from decoy_engine.safe_output import SafeText

    name = _declared_name(parts, config)
    if name is None:
        counts = {"n": count_slot(cast("int", parts[-1]) + 1)}
        return _typed(SafeText.literal_template(", column {n}", counts=counts))
    return _typed(SafeText.literal_template(", column '{n}'", names={"n": name_slot(name)}))


@lru_cache(maxsize=1)
def _schema() -> dict[str, Any]:
    from decoy_engine.config import PipelineConfig

    return PipelineConfig.model_json_schema()


def _branches(node: dict[str, Any]) -> list[dict[str, Any]]:
    """The concrete schemas a node can be: references and unions resolved."""
    if "$ref" in node:
        return _branches(_schema()["$defs"][node["$ref"].rsplit("/", 1)[-1]])
    union = node.get("anyOf") or node.get("oneOf") or node.get("allOf")
    if union:
        return [found for option in union for found in _branches(option)]
    return [node]


def _nodes_at(parts: list[str | int]) -> list[dict[str, Any]]:
    nodes = _branches(_schema())
    for part in parts:
        below: list[dict[str, Any]] = []
        for node in nodes:
            if isinstance(part, int):
                step = node.get("items")
            else:
                step = node.get("properties", {}).get(part, node.get("additionalProperties"))
            if isinstance(step, dict):
                below.extend(_branches(step))
        nodes = below
    return nodes


def _keys_at(parts: list[str | int]) -> set[str]:
    return {key for node in _nodes_at(parts) for key in node.get("properties", {})}


def _kinds_at(parts: list[str | int]) -> list[str]:
    """The schema types a value at this place can have, or none when the schema does not give at
    most two of them from `_KINDS`."""
    types: list[str] = []
    for node in _nodes_at(parts):
        kind = node.get("type")
        if kind == "null":
            continue
        if kind not in _KINDS or "enum" in node:
            return []
        types.append(cast("str", kind))
    found = list(dict.fromkeys(types))
    return found if len(found) <= 2 else []
