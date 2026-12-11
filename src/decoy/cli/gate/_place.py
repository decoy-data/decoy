"""Where in the config an engine refusal points, as text that holds no config value.

The engine's `path` is a dotted string that can carry a column name, a table name, and for a
few checks a config value (`...fpe_join_group.<value>`). Splitting it on dots misreads a name
that holds a dot. So this module is the one reader of an exception's `.path`: it walks the text
left to right against the loaded config and keeps a token only when the token is

- `*` or an integer index,
- a property name of the pipeline schema,
- a declared name, matched whole (the longest one wins): the `name` of an entry in `tables`,
  `columns` or `generate_columns`, or a key under `sources` or `targets`, or
- a key the config writes at that exact node, only on a column entry or on its
  `provider_config` or `strategy_config`, never deeper.

The first token that fails ends the path, and the rest is dropped. With no config only the first
two kinds pass.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import name_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

# What the engine prints in place of a table or column name it refuses to show.
_REFUSED_NAME = "<name>"
_INDEX = re.compile(r"\[(\d+|\*)\]")
_TOKEN = re.compile(r"[^.\[]+")


@lru_cache(maxsize=1)
def _schema_keys() -> frozenset[str]:
    """Every property name the pipeline schema declares, at any depth."""
    from decoy_engine.config import PipelineConfig

    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                found.update(k for k in props if isinstance(k, str))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(PipelineConfig.model_json_schema())
    return frozenset(found)


@dataclass(frozen=True)
class ConfigPlace:
    """The accepted part of a path: its text and the names the walk met."""

    location: str | None = None
    table: str | None = None
    column: str | None = None
    option: str | None = None

    def where(self) -> SafeText | None:
        """` At table 'T', column 'C'[, option 'O'].`, or None without a table and a column."""
        from decoy_engine.safe_output import SafeText

        if self.table is None or self.column is None:
            return None
        names = {"table": name_slot(self.table), "column": name_slot(self.column)}
        if self.option is None:
            return cast(
                "SafeText",
                SafeText.literal_template(" At table '{table}', column '{column}'.", names=names),
            )
        names["option"] = name_slot(self.option)
        return cast(
            "SafeText",
            SafeText.literal_template(
                " At table '{table}', column '{column}', option '{option}'.", names=names
            ),
        )


def _names(node: object) -> list[tuple[str, object]]:
    """The (name, value) pairs a node declares: list entries by `name`, or the keys of a map."""
    if isinstance(node, list):
        return [
            (e["name"], e) for e in node if isinstance(e, dict) and isinstance(e.get("name"), str)
        ]
    if isinstance(node, dict):
        return [(k, v) for k, v in node.items() if isinstance(k, str)]
    return []


def _longest(text: str, names: list[tuple[str, object]]) -> tuple[str, object] | None:
    best: tuple[str, object] | None = None
    for name, value in names:
        if name and (text == name or text.startswith((name + ".", name + "["))):
            if best is None or len(name) > len(best[0]):
                best = (name, value)
    return best


class _Walk:
    """The cursor of one walk: the config node it stands on and what the names so far are."""

    def __init__(self, config: object) -> None:
        self.node: object = config if isinstance(config, dict) else None
        self.kind = "root"
        self.table: str | None = None
        self.column: str | None = None
        self.options: list[str] = []
        self.table_end = 0

    def enter(self, name: str | None, entry: object) -> None:
        """Step into one entry of a list or map; `name` is its declared name when it has one."""
        if self.kind == "table-list" and name is not None:
            self.table = name
        elif self.kind == "column-list" and name is not None:
            self.column = name
        self.kind = "column-entry" if self.kind == "column-list" else "entry"
        self.node = entry

    def step(self, token: str) -> bool:
        """Take one bare token. False when it is not allowed here."""
        if self.kind == "written":
            return False  # a written value is the user's data: nothing below it is a name
        if token.isdigit() or token == "*":
            if self.kind not in ("table-list", "column-list") and not isinstance(self.node, list):
                return False
            entry = None
            if isinstance(self.node, list) and token.isdigit() and int(token) < len(self.node):
                entry = self.node[int(token)]
            if self.kind in ("table-list", "column-list"):
                name = entry.get("name") if isinstance(entry, dict) else None
                self.enter(name if isinstance(name, str) else None, entry)
                return True
            self.node, self.kind = entry, "other"
        elif self.kind in ("table-list", "column-list", "name-map"):
            return False
        elif token in _schema_keys():
            self.node = self.node.get(token) if isinstance(self.node, dict) else None
            self.kind = _KIND_OF_KEY.get(token, "other")
        elif self.kind in ("column-entry", "options") and isinstance(self.node, dict):
            if token not in self.node:
                return False
            self.node, self.kind = self.node[token], "written"
        else:
            return False
        if self.column is not None:
            self.options.append(token)
        return True


_KIND_OF_KEY = {
    "tables": "table-list",
    "columns": "column-list",
    "generate_columns": "column-list",
    "sources": "name-map",
    "targets": "name-map",
    "provider_config": "options",
    "strategy_config": "options",
}


def _ambiguous(text: str, names: list[tuple[str, object]]) -> bool:
    """True when `text` could be an option of a short name or a longer declared name.

    `person` and `person.opt` both fit `person.opt.x`. If `person` itself writes `opt`, the path
    may be an option of `person`, so no single column can be named.
    """
    for name, value in names:
        if name and text.startswith(name + ".") and isinstance(value, dict):
            nxt = _TOKEN.match(text, len(name) + 1)
            longer = (n for n, _ in names if len(n) > len(name) and _fits(text, n))
            if nxt is not None and nxt.group() in value and any(longer):
                return True
    return False


def _fits(text: str, name: str) -> bool:
    return text == name or text.startswith((name + ".", name + "["))


def config_place(path: object, config: object) -> ConfigPlace:
    """Walk `path` against `config` and return the accepted prefix and the names met."""
    if not isinstance(path, str) or not path:
        return ConfigPlace()
    walk = _Walk(config)
    pos = end = 0
    while pos < len(path):
        index = _INDEX.match(path, pos)
        if index is not None:
            if not walk.step(index.group(1)):
                break
            pos = index.end()
        else:
            if pos > 0:
                if path[pos] != ".":
                    break
                pos += 1
            text = path[pos:]
            names = walk.kind in ("table-list", "column-list", "name-map")
            if walk.kind == "column-list" and _ambiguous(text, _names(walk.node)):
                end = walk.table_end
                walk.column, walk.options = None, []
                break
            hit = _longest(text, _names(walk.node)) if names else None
            if names and hit is None and _longest(text, [(_REFUSED_NAME, None)]) is not None:
                hit = (_REFUSED_NAME, None)  # the engine's own stand-in for a name it withheld
            if hit is not None:
                name, value = hit
                walk.enter(None if walk.kind == "name-map" or value is None else name, value)
                pos += len(name)
                if walk.kind == "entry" and walk.table == name:
                    walk.table_end = pos
            else:
                found = _TOKEN.match(path, pos)
                if found is None or not walk.step(found.group()):
                    break
                pos = found.end()
        end = pos
    option = ".".join(walk.options) if walk.column is not None and walk.options else None
    return ConfigPlace(path[:end] or None, walk.table, walk.column, option)
