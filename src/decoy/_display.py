"""The one rule for a user-chosen word that reaches output as a name, a code or a location.

A table, column, source or target key, and a connector or option word in a `.decoy` file, can be
any text, a URL with a password included. `shown` returns a bare word as it is and `<withheld>`
for anything else. `shown_path` applies it to each segment of a dotted location, keeping the
dots and the `[n]` or `[*]` index tokens. Every sink that prints one calls these: the preflight
check, the gate finding and the language diagnostic. Stdlib only.
"""

from __future__ import annotations

import re

WITHHELD = "<withheld>"
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
_INDEX = re.compile(r"\[(?:\d+|\*)\]\Z")
_BRACKETED = re.compile(r"(\[[^\]]*\])")


def shown(text: str) -> str:
    """`text` when it is a short bare word, else `<withheld>`."""
    return text if _WORD.match(text) else WITHHELD


def shown_path(location: str) -> str:
    """`location` with every segment that is not a bare word or an index replaced."""
    out: list[str] = []
    for piece in _BRACKETED.split(location):
        if not piece:
            continue
        if piece.startswith("["):
            out.append(piece if _INDEX.match(piece) else f"[{WITHHELD}]")
        else:
            out.append(".".join(shown(seg) if seg else seg for seg in piece.split(".")))
    return "".join(out)


def shown_list(text: str) -> str:
    """`shown` for each part of a `, ` separated list (a field that names several words)."""
    return ", ".join(shown(part) for part in text.split(", "))
