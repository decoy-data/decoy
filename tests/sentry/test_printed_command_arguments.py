"""Sentry: a value put into a printed command goes through `decoy._shell_args`.

It reads every f-string under `src/` and looks at each value that follows the start of a command
a reader copies.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy"
WRITERS = frozenset({"path_arg", "name_arg"})
# Values that are no name or path of the user: a fixed flag string, an event's status word and a
# bundled preset's name.
FIXED = frozenset({"header_flag", "status", "preset"})
_COMMAND = re.compile(
    r"(\bdecoy (scan|run|validate|report|unmask|show|upgrade|models|list|fit|init)\b[^`\n]* "
    r"|\bhead |--(table|model|config|output)[ =])$"
)


def _passes(value: ast.expr) -> bool:
    if isinstance(value, ast.Call):
        return getattr(value.func, "id", getattr(value.func, "attr", None)) in WRITERS
    name = getattr(value, "id", None)
    return name is not None and (name in FIXED or name.isupper())


def unwritten_values(source: str) -> list[int]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.JoinedStr):
            continue
        before = ""
        for part in node.values:
            if isinstance(part, ast.Constant):
                before += str(part.value)
                continue
            if _COMMAND.search(before) and not _passes(part.value):
                found.append(part.value.lineno)
            before += "{}"
    return found


def test_every_value_in_a_printed_command_goes_through_the_writer() -> None:
    found = {
        str(path.relative_to(SRC)): lines
        for path in sorted(SRC.rglob("*.py"))
        if (lines := unwritten_values(path.read_text(encoding="utf-8")))
    }
    assert not found, f"use _shell_args.path_arg or name_arg: {found}"


def test_the_sentry_sees_a_raw_value() -> None:
    assert unwritten_values('f"decoy scan fields {path}"') == [1]
    assert unwritten_values('f"decoy run {path_arg(p)} --rows {ROWS}"') == []
