"""Where in the config an engine refusal points, as text that holds no config value.

The engine's `path` is a dotted string that can carry a column name, a table name, and for a
few checks a config value (`...fpe_join_group.<value>`). So this module is the one reader of an
exception's `.path`: it walks the text left to right against the loaded config and keeps only
what the config declares, under four rules.

1. A name slot (after `tables`, `columns`, `generate_columns`, `relationships`, `sources` or
   `targets`) takes a declared name only when exactly one declared name fits the rest of the
   path (equal to it, or followed by `.` or `[`) and the name passes the name-slot display
   rule. Zero or several fits, or a name the rule refuses, cut the path before the slot
   keyword, and no table or column is set below that point.
2. After a column, at most one `provider_config` or `strategy_config`, then ONE token (a schema
   key, or a key written at that node). That token ends the path.
3. An index (`[n]`, `.n`, `*`) is taken only directly at a `tables`, `columns`,
   `generate_columns` or `relationships` slot. Elsewhere it ends the path.
4. A declared name that is all digits or `*` cuts at the slot.

Anywhere else only schema keys (property names of the pipeline schema) pass. With no config
there are no declared names, so only rule 3 and schema keys pass.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, cast

from decoy import operands
from decoy._display import Loc, is_plain
from decoy._safe_slots import count_slot, name_slot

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

    location: Loc | None = None
    table: str | None = None
    column: str | None = None
    option: str | None = None
    relationship: int | None = None

    def where(self) -> SafeText | None:
        """` At table 'T', column 'C'[, option 'O'].` or ` At relationships[N].`, or None when the
        path names neither a column nor a relationship."""
        from decoy_engine.safe_output import SafeText

        if self.relationship is not None:
            counts = {"n": count_slot(self.relationship)}
            return cast(
                "SafeText", SafeText.literal_template(" At relationships[{n}].", counts=counts)
            )
        if self.table is None or self.column is None:
            return None
        names = {"table": name_slot(self.table), "column": name_slot(self.column)}
        if self.option is None:
            return cast(
                "SafeText",
                SafeText.literal_template(" At table '{table}', column '{column}'.", names=names),
            )
        # One slot for each token: the name rule refuses a dot, so a joined name never shows.
        node, _, key = self.option.partition(".")
        names["option"] = name_slot(node)
        if not key:
            return cast(
                "SafeText",
                SafeText.literal_template(
                    " At table '{table}', column '{column}', option '{option}'.", names=names
                ),
            )
        names["key"] = name_slot(key)
        return cast(
            "SafeText",
            SafeText.literal_template(
                " At table '{table}', column '{column}', option '{option}.{key}'.", names=names
            ),
        )


_SLOTS = {
    "tables": "list",
    "columns": "list",
    "generate_columns": "list",
    "relationships": "list",
    "sources": "map",
    "targets": "map",
}
_OPTION_NODES = ("provider_config", "strategy_config")


def _printable(name: str) -> bool:
    """True when the shared display rule prints `name` unchanged (a bare word)."""
    return is_plain(name)


def _names(node: object) -> dict[str, object]:
    """The declared names of a slot node: list entries by `name`, or the keys of a map."""
    if isinstance(node, list):
        return {
            e["name"]: e
            for e in reversed(node)
            if isinstance(e, dict) and isinstance(e.get("name"), str)
        }
    if isinstance(node, dict):
        return {k: v for k, v in node.items() if isinstance(k, str)}
    return {}


def _fits(text: str, name: str) -> bool:
    return bool(name) and (text == name or text.startswith((name + ".", name + "[")))


def _only(text: str, names: dict[str, object]) -> tuple[str, object] | None:
    """The one declared name that fits `text`, or None when none or several fit."""
    hits = [n for n in names if _fits(text, n)]
    return (hits[0], names[hits[0]]) if len(hits) == 1 else None


def _boundary(path: str, pos: int) -> bool:
    return pos == len(path) or path[pos] in ".["


class _Walk:
    """One pass over a path: the accepted length and the names met."""

    def __init__(self, path: str, config: object) -> None:
        self.path = path
        self.node: object = config if isinstance(config, dict) else None
        self.pos = 0
        self.end = 0
        self.table: str | None = None
        self.column: str | None = None
        self.relationship: int | None = None
        self.in_column = False
        self.cut = 0
        self.options: list[str] = []
        # Where each declared name sits in `path`, so the location keeps it as one segment.
        self.spans: dict[int, int] = {}

    def token(self) -> re.Match[str] | None:
        """The next bare token, consuming its leading dot; None when the path does not go on."""
        at = self.pos
        if at >= len(self.path):
            return None
        if at:
            if self.path[at] != ".":
                return None
            at += 1
        found = _TOKEN.match(self.path, at)
        return found if found is not None and found.group() else None

    def run(self) -> None:
        while self.pos < len(self.path):
            found = self.token()
            if found is None or found.group() not in _schema_keys():
                return
            word = found.group()
            start = self.pos
            self.pos = found.end()
            if word in _SLOTS:
                if not self.slot(word, start):
                    return
            else:
                self.end = self.pos
                self.node = self.node.get(word) if isinstance(self.node, dict) else None
            if self.in_column:
                self.option_part()
                return

    def slot(self, word: str, start: int) -> bool:
        """Take the entry after a slot keyword. False when the walk stops."""
        names = _names(self.node.get(word) if isinstance(self.node, dict) else None)
        entries = self.node.get(word) if isinstance(self.node, dict) else None
        before = start or self.pos  # a cut falls before the keyword, or after a leading one
        self.cut = before
        self.end = self.pos
        if self.pos == len(self.path):
            return False
        if self.path[self.pos] == "[":
            index = _INDEX.match(self.path, self.pos)
            if index is None or _SLOTS[word] != "list":
                self.end = before
                return False
            return self.entry(word, index.group(1), entries, index.end())
        text = self.path[self.pos + 1 :]
        if self.path[self.pos] != ".":
            self.end = before
            return False
        fits = [n for n in names if _fits(text, n)]
        if len(fits) > 1 or (fits and (fits[0] == "*" or fits[0].isdigit())):
            self.end = before
            return False
        if fits:
            name = operands.owned(fits[0])  # a name the validated config declares
            self.spans[self.pos + 1] = self.pos + 1 + len(name)
            self.pos += 1 + len(name)
            self.attribute(word, name if _SLOTS[word] == "list" and _printable(name) else None)
            self.end = self.pos
            self.node = names[name]
            return True
        found = _TOKEN.match(self.path, self.pos + 1)
        tok = found.group() if found is not None else ""
        if (
            found is None
            or _SLOTS[word] != "list"
            or not (tok.isdigit() or tok in ("*", _REFUSED_NAME))
        ):
            self.end = before
            return False
        return self.entry(word, tok, entries, found.end())

    def entry(self, word: str, tok: str, entries: object, stop: int) -> bool:
        """Take an index, `*` or the engine's `<name>` stand-in as the entry of a list slot."""
        if not _boundary(self.path, stop):
            self.end = self.cut
            return False
        value = None
        if tok.isdigit() and isinstance(entries, list) and int(tok) < len(entries):
            value = entries[int(tok)]
            if word == "relationships":
                self.relationship = int(tok)
        name = value.get("name") if isinstance(value, dict) else None
        self.pos = stop
        self.attribute(
            word, operands.owned(name) if isinstance(name, str) and _printable(name) else None
        )
        self.end = stop
        self.node = value
        return True

    def attribute(self, word: str, name: str | None) -> None:
        if word == "tables":
            self.table = name
        elif word in ("columns", "generate_columns"):
            self.column = name
            self.in_column = True

    def option_part(self) -> None:
        """Rule 2: an optional option node, then one terminal token."""
        for step in range(2):
            found = self.token()
            if found is None:
                return
            word = found.group()
            if step == 0 and word in _OPTION_NODES:
                self.accept(word)
                self.node = self.node.get(word) if isinstance(self.node, dict) else None
                continue
            written = isinstance(self.node, dict) and word in self.node
            if word in _schema_keys() or written:
                self.accept(word)
            return

    def accept(self, word: str) -> None:
        self.pos = self.end = self.pos + (1 if self.pos else 0) + len(word)
        self.options.append(word)


def config_place(path: object, config: object) -> ConfigPlace:
    """Walk `path` against `config` and return the accepted prefix and the names met."""
    if not isinstance(path, str) or not path:
        return ConfigPlace()
    walk = _Walk(path, config)
    walk.run()
    column = walk.column
    option = ".".join(walk.options) if column is not None and walk.options else None
    table = walk.table
    # A declared name is one segment: the walk's own spans go to the one tokenizer.
    return ConfigPlace(
        Loc.tokenize(path[: walk.end], spans=walk.spans), table, column, option, walk.relationship
    )
