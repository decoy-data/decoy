"""Where the bundled `.decoy` twins are, and how to split one into header and program."""

from __future__ import annotations

from pathlib import Path

import decoy.templates

TWINS = Path(decoy.templates.__file__).parent


def split_header(text: str) -> tuple[str, str]:
    """The leading comment lines (a keyed template's secret guidance) and the program after them."""
    lines = text.splitlines(keepends=True)
    count = 0
    while count < len(lines) and lines[count].startswith("#"):
        count += 1
    return "".join(lines[:count]), "".join(lines[count:])


def program_of(path: Path) -> str:
    """The twin's program text, without its leading comment header."""
    return split_header(path.read_text(encoding="utf-8"))[1]
