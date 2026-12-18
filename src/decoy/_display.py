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

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence

WITHHELD = "<withheld>"
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
_INDEX = re.compile(r"\[(\d+|\*)\]")
_STAR = "*"
_NAMESPACES = "namespaces"
_TOKEN = re.compile(r"[^.\[]+")

Segment = str | int


def shown(text: str) -> str:
    """`text` when it is a short bare word, else `<withheld>`."""
    return text if _WORD.match(text) else WITHHELD


def shown_namespace(text: str) -> str:
    """A namespace for output: `ns#` and eight hex characters of the SHA-256 of the full text.

    No namespace text reaches output, so neither a namespace the user wrote nor the engine's
    default (which carries provider settings such as the locale) can leak. Columns that share a
    namespace show the same value, and the text cannot be read back."""
    return f"ns#{hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]}"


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
        return cls.tokenize(text, names=_declared(config))

    @classmethod
    def tokenize(
        cls,
        text: str | None,
        *,
        names: Iterable[str] = (),
        spans: Mapping[int, int] | None = None,
    ) -> Loc | None:
        """The one tokenizer for a dotted engine path.

        After the separator (or at the start) a declared name is taken whole before any dot or
        bracket inside it is read, so a key that begins with `.` or `[0]` keeps its prefix.
        `names` are matched longest first. `spans` is the walk's own record of where each
        declared name sits (`{start: end}`); with it the path is already vetted, so a word
        that is not bare is kept and shown withheld instead of ending the path."""
        if not text:
            return None
        ordered = sorted(names, key=len, reverse=True)
        segments: list[Segment] = []
        pos = 0
        while pos < len(text):
            joined = pos > 0 and text[pos] == "."
            if (pos > 0 and not joined and text[pos] != "[") or (pos + joined >= len(text)):
                break
            pos += joined
            step = _step(text, pos, ordered, spans, at_name=pos == 0 or joined)
            if step is None:
                break
            segment, pos, more = step
            segments.append(segment)
            if not more:
                break
        return cls(_display(segments), tuple(segments)) if segments else None

    @property
    def lookup_text(self) -> str:
        """The raw segments as a dotted path, for `locate`. Never print it."""
        out = ""
        for seg in self.raw:
            out += f"[{seg}]" if isinstance(seg, int) else (f".{seg}" if out else seg)
        return out


def is_namespace_key(segments: Sequence[Segment], index: int) -> bool:
    """True when segment `index` is the key right under top-level `namespaces`.

    The one rule for which location segment is a namespace; `_display` and the typed-text
    renderer `loc_text` both ask it, so neither can show the key's text."""
    return index == 1 and segments[0] == _NAMESPACES and isinstance(segments[1], str)


def _display(segments: Iterable[Segment]) -> str:
    raw = tuple(segments)
    out = ""
    for index, seg in enumerate(raw):
        if isinstance(seg, int):
            out += f"[{seg}]"
        elif seg == _STAR:
            out += "[*]"
        else:
            # A namespace key shows as `ns#` and a hash, like every other displayed namespace,
            # never as the text the user wrote.
            word = shown_namespace(seg) if is_namespace_key(raw, index) else shown(seg)
            out += f".{word}" if out else word
    return out


def _step(
    text: str,
    pos: int,
    ordered: list[str],
    spans: Mapping[int, int] | None,
    *,
    at_name: bool,
) -> tuple[Segment, int, bool] | None:
    """The segment at `pos`, where it ends, and whether the path goes on. None ends the path.

    A declared name comes first (only after a separator or at the start), then an index, then a
    plain word. With `spans` the path is vetted, so every word goes on; without them a word that
    is not bare ends the path, since the rest of it may hold the same text."""
    if at_name:
        stop = _declared_stop(text, pos, ordered, spans)
        if stop is not None:
            return text[pos:stop], stop, True
    index = _INDEX.match(text, pos)
    if index is not None:
        token = index.group(1)
        return (_STAR if token == _STAR else int(token)), index.end(), True
    found = _TOKEN.match(text, pos)
    if found is None:
        return None
    word = found.group()
    if spans is not None and word.isdigit():
        return int(word), found.end(), True
    return word, found.end(), spans is not None or bool(_WORD.match(word))


def _declared_stop(
    text: str, pos: int, ordered: list[str], spans: Mapping[int, int] | None
) -> int | None:
    """The end of the declared name that starts at `pos`, or None when none does."""
    if spans is not None:
        stop = spans.get(pos)
        return stop if stop is not None and stop <= len(text) else None
    name = next((n for n in ordered if _starts_segment(text, pos, n)), None)
    return None if name is None else pos + len(name)


def _starts_segment(text: str, pos: int, name: str) -> bool:
    if not name or not text.startswith(name, pos):
        return False
    after = pos + len(name)
    return after == len(text) or text[after] in ".["


def _declared(config: object) -> set[str]:
    """Every mapping key and every `name` value in `config`, at any depth.

    Iterative and visiting each container once by identity, so a YAML alias that points back at
    its own parent (`a: &a [*a]`) ends the walk instead of recursing."""
    found: set[str] = set()
    seen: set[int] = set()
    stack: list[object] = [config]
    while stack:
        node = stack.pop()
        if not isinstance(node, (Mapping, list)) or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, Mapping):
            for key, value in node.items():
                if isinstance(key, str):
                    found.add(key)
                if key == "name" and isinstance(value, str):
                    found.add(value)
                stack.append(value)
        else:
            stack.extend(node)
    return found
