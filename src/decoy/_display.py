"""The one rule for a user-chosen word that reaches output as a name, a code or a location.

A table, column, source or target key, and a connector or option word in a `.decoy` file, can be
any text, a URL with a password included. `shown` returns a bare word as it is and `<withheld>`
for anything else.

A location is built from its segments, never cut from a joined string: a key can hold a dot or a
comma, so only the code that holds the key knows where it starts and ends. `Loc.of("sources",
key, "path")` runs `shown` on each text segment once and keeps the original segments for the line
lookup. An int segment is an index and shows as `[n]`. `Loc.parse` builds one from the engine's
dotted path, matching the names the config declares as whole segments. Every sink that prints a
location takes a `Loc` and refuses a plain `str`. Stdlib only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

WITHHELD = "<withheld>"
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
_INDEX = re.compile(r"\[(\d+|\*)\]")
_STAR = "*"
_BOUNDARY = re.compile(r"[.\[]")

Segment = str | int


def shown(text: str) -> str:
    """`text` when it is a short bare word, else `<withheld>`."""
    return text if _WORD.match(text) else WITHHELD


def shown_items(items: Sequence[str]) -> str:
    """The words of a list slot, each checked on its own, joined with `, `."""
    return ", ".join(shown(item) for item in items)


class Loc(str):
    """A location as display text, built from segments. `raw` holds the original segments.

    The text is the only thing a sink prints. `raw` is for the line lookup and is never printed:
    `lookup_text` joins it the way the engine writes a path.
    """

    raw: tuple[Segment, ...]

    def __new__(cls, display: str, raw: tuple[Segment, ...]) -> Loc:
        self = super().__new__(cls, display)
        self.raw = raw
        return self

    @classmethod
    def of(cls, *segments: Segment) -> Loc:
        """A location from its segments: text segments through `shown`, ints as `[n]`."""
        return cls(_display(segments), tuple(segments))

    @classmethod
    def parse(cls, text: str | None, config: object) -> Loc | None:
        """The location of an engine path, split by the names `config` declares.

        A declared key or name is one segment, whatever dots or brackets it holds, so a URL key
        cannot be cut in the middle. A segment the config does not declare shows only when it is
        a bare word, and the path ends there when it is not: what follows could be the rest of
        the same text. Returns None for no path."""
        if not text:
            return None
        names = sorted(_declared(config), key=len, reverse=True)
        segments: list[Segment] = []
        pos = 0
        while pos < len(text):
            if text[pos] == ".":
                pos += 1
                continue
            index = _INDEX.match(text, pos)
            if index is not None:
                token = index.group(1)
                segments.append(_STAR if token == _STAR else int(token))
                pos = index.end()
                continue
            name = next((n for n in names if _starts_segment(text, pos, n)), None)
            if name is None:
                end = _BOUNDARY.search(text, pos)
                word = text[pos : end.start() if end else len(text)]
                segments.append(word)
                if not _WORD.match(word):
                    break  # an undeclared word that is not bare: its rest may hold the same text
                pos += len(word)
                continue
            segments.append(name)
            pos += len(name)
        return cls(_display(segments), tuple(segments))

    @property
    def lookup_text(self) -> str:
        """The raw segments as a dotted path, for `locate`. Never print it."""
        out = ""
        for seg in self.raw:
            out += f"[{seg}]" if isinstance(seg, int) else (f".{seg}" if out else seg)
        return out


def _display(segments: Iterable[Segment]) -> str:
    out = ""
    for seg in segments:
        if isinstance(seg, int):
            out += f"[{seg}]"
        elif seg == _STAR:
            out += "[*]"
        else:
            out += f".{shown(seg)}" if out else shown(seg)
    return out


def _starts_segment(text: str, pos: int, name: str) -> bool:
    if not name or not text.startswith(name, pos):
        return False
    after = pos + len(name)
    return after == len(text) or text[after] in ".["


def _declared(config: object) -> set[str]:
    """Every mapping key and every `name` value in `config`, at any depth."""
    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if isinstance(key, str):
                    found.add(key)
                if key == "name" and isinstance(value, str):
                    found.add(value)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(config)
    return found
