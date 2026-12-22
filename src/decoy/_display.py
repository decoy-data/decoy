"""The one rule for a user-chosen word that reaches output as a name, a code or a location.

A table, column, source or target key, and a connector or option word in a `.decoy` file, can be
any text, a URL with a password included. `shown` returns a bare word as it is and `<withheld>`
for anything else.

A location is built from its segments, never cut from a joined string: a key can hold a dot or a
comma, so only the code that holds the key knows where it starts and ends. `Loc.of("sources",
key, "path")` runs `shown` on each text segment once and keeps the original segments for the line
lookup. An int segment is an index and shows as `[n]`; `STAR` is the `[*]` wildcard and is not a
text segment, so a key written `*` stays a key. `Loc.parse` builds one from the engine's dotted
path by walking the config from its root: a key is one segment of its own mapping, whatever dots
or brackets it holds. `loc_parts` is the one classifier every renderer loops over. Every sink that
prints a location takes a `Loc` and refuses a plain `str`. Stdlib only.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence

WITHHELD = "<withheld>"
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
_INDEX = re.compile(r"\[(\d+|\*)\]")
_NAMESPACES = "namespaces"
_TOKEN = re.compile(r"[^.\[]+")


class _Star:
    """The `[*]` wildcard of an engine path. Not a `str`, so a key written `*` never equals it."""

    def __str__(self) -> str:
        return "*"

    def __repr__(self) -> str:
        return "STAR"


STAR = _Star()

Segment = str | int | _Star


def is_plain(text: str) -> bool:
    """True when `text` is a short bare word, so `shown` prints it as it is. The literal
    `<withheld>` is not one."""
    return _WORD.match(text) is not None


def shown(text: str) -> str:
    """`text` when it is a short bare word, else `<withheld>`."""
    return text if is_plain(text) else WITHHELD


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
        """The location of an engine path, read by walking `config` from its root.

        In a mapping the next segment is one of that mapping's own keys, whatever dots or
        brackets it holds, and it is kept as text (a number key too: `[123]` there is a key, not
        an index). Exactly one key must fit; when several do, the path ends before them. In a
        list only `[n]` and `[*]` are read. Where the config holds nothing for a segment (a
        schema field it lacks) the segment shows only when it is a bare word, and the path ends
        there when it is not. Directly under the root `namespaces` nothing else is read: a key
        that does not fit ends the path at `namespaces`. Returns None for no path."""
        if not text:
            return None
        segments: list[Segment] = []
        node: object = config
        pos = 0
        while pos < len(text):
            joined = pos > 0 and text[pos] == "."
            if (pos > 0 and not joined and text[pos] != "[") or (pos + joined >= len(text)):
                break
            pos += joined
            under_namespaces = segments == [_NAMESPACES]
            step = _walk(text, pos, node, at_name=pos == 0 or joined, strict=under_namespaces)
            if step is None:
                break
            segment, pos, node, more = step
            segments.append(segment)
            if not more:
                break
        return cls(_display(segments), tuple(segments)) if segments else None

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
            out += f"[{seg}]" if isinstance(seg, int) else (f".{seg}" if out else str(seg))
        return out


def loc_parts(raw: Sequence[Segment]) -> list[tuple[str, str]]:
    """The one classifier for a location: `(kind, word)` for each segment.

    Kinds are `index` (`word` is the number), `star` (the `[*]` wildcard), `namespace` (`word` is
    the `ns#` label) and `name` (`word` is the raw text, for the caller's own name rule). The
    segment right under the top-level `namespaces` is a namespace whatever its type, so no
    renderer can show the key's text; `_display` and the typed-text `loc_text` loop over this and
    hold no rules of their own."""
    parts: list[tuple[str, str]] = []
    for index, seg in enumerate(raw):
        if index == 1 and raw[0] == _NAMESPACES and not isinstance(seg, _Star):
            parts.append(("namespace", shown_namespace(str(seg))))
        elif isinstance(seg, _Star):
            parts.append(("star", "*"))
        elif isinstance(seg, int):
            parts.append(("index", str(seg)))
        else:
            parts.append(("name", seg))
    return parts


def _display(segments: Iterable[Segment]) -> str:
    out = ""
    for kind, word in loc_parts(tuple(segments)):
        if kind == "index":
            out += f"[{word}]"
        elif kind == "star":
            out += "[*]"
        else:
            shown_word = word if kind == "namespace" else shown(word)
            out += f".{shown_word}" if out else shown_word
    return out


def _walk(
    text: str, pos: int, node: object, *, at_name: bool, strict: bool
) -> tuple[Segment, int, object, bool] | None:
    """The segment at `pos`, where it ends, the config below it and whether the path goes on.

    None ends the path. `strict` (directly under root `namespaces`) takes only a key of `node`."""
    if isinstance(node, Mapping):
        found = _mapping_key(text, pos, node, at_name=at_name)
        if found is not None:
            key, end = found
            return str(key), end, node[key], True
    bracket = _INDEX.match(text, pos)
    if bracket is not None:
        token = bracket.group(1)
        if token == "*":
            return STAR, bracket.end(), None, True
        if isinstance(node, Mapping) or strict:
            return None
        number = int(token)
        below = node[number] if isinstance(node, list) and number < len(node) else None
        return number, bracket.end(), below, True
    word = _TOKEN.match(text, pos)
    if strict or word is None:
        return None
    if word.group() == "*":  # the engine also writes a list wildcard as `.*`
        return STAR, word.end(), None, True
    return word.group(), word.end(), None, bool(_WORD.match(word.group()))


def _mapping_key(
    text: str, pos: int, node: Mapping[object, object], *, at_name: bool
) -> tuple[object, int] | None:
    """The one key of `node` that starts at `pos` as a whole segment, with where it ends.

    After a separator the key's own text is matched before any dot or bracket inside it is read;
    a number key also matches its `[n]` bracket spelling. Two different texts that fit give
    None, so the caller ends the path rather than guess."""
    fits: dict[str, object] = {}
    bracket = _INDEX.match(text, pos)
    for key in node:
        if isinstance(key, bool) or not isinstance(key, (str, int)):
            continue
        name = str(key)
        if at_name and _starts_segment(text, pos, name):
            fits.setdefault(name, key)
        elif bracket is not None and isinstance(key, int) and bracket.group(1) == name:
            fits.setdefault(f"[{name}]", key)
    if len(fits) != 1:
        return None
    label, key = next(iter(fits.items()))
    return key, pos + len(label)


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
        return (STAR if token == "*" else int(token)), index.end(), True
    found = _TOKEN.match(text, pos)
    if found is None:
        return None
    word = found.group()
    if word == "*":  # the engine also writes a list wildcard as `.*`; a declared key `*` came first
        return STAR, found.end(), True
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
