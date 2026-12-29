"""Sentry: a value put into a printed command goes through `decoy.safe_url`.

It reads every module under `src/` and looks at each value that follows the start of a command a
reader copies: inside an f-string, in a concatenation, in a `.format` template, and as a separate
argument of a `print` or `echo` call.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.main import get_command

from decoy.__main__ import app

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy"
WRITERS = frozenset({"path_arg", "name_arg"})
# Values that are no name or path of the user: a fixed flag string and an event's status word.
FIXED = frozenset({"header_flag", "status"})
PRINTERS = frozenset({"print", "echo", "secho"})
# Helpers that only colour the text they are given.
STYLES = frozenset({"code", "hint"})
# Every command and group the app registers, so a new one is read without an edit here.
_COMMANDS = "|".join(re.escape(name) for name in sorted(get_command(app).commands))  # type: ignore[attr-defined]
_COMMAND = re.compile(
    rf"(\bdecoy ({_COMMANDS})\b[^`\n:]* |\bhead |--(table|model|config|output|vault)[ =])$"
)


def _name(node: ast.expr) -> str | None:
    return getattr(node, "id", getattr(node, "attr", None))


def _passes(value: ast.expr) -> bool:
    if isinstance(value, ast.Call) and _name(value.func) in STYLES and len(value.args) == 1:
        value = value.args[0]
    if isinstance(value, ast.Call):
        return _name(value.func) in WRITERS
    name = getattr(value, "id", None)
    return name is not None and (name in FIXED or name.isupper())


def _text(part: ast.expr) -> str | None:
    """The literal text of a part, also when a style helper wraps it."""
    if isinstance(part, ast.Call) and len(part.args) == 1:
        part = part.args[0]
    if isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add):
        texts = [_text(piece) for piece in _added(part)]
        return None if None in texts else "".join(t for t in texts if t is not None)
    if isinstance(part, ast.Constant) and isinstance(part.value, str):
        return part.value
    return None


def _added(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [*_added(node.left), *_added(node.right)]
    return [node]


def _lines_of_text(tree: ast.AST) -> Iterator[tuple[list[ast.expr], str]]:
    """Every run of parts that is printed as one text, with what stands between two parts."""
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            yield [p.value if isinstance(p, ast.FormattedValue) else p for p in node.values], ""
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            yield _added(node), ""
        elif isinstance(node, ast.Call) and _name(node.func) in PRINTERS:
            yield node.args, " "


def _unwritten_in_format(node: ast.AST) -> bool:
    if not (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "format"):
        return False
    template = _text(node.func.value)  # type: ignore[attr-defined]
    values = [*node.args, *(k.value for k in node.keywords)]
    return (
        template is not None
        and any(_COMMAND.search(template[: m.start()]) for m in re.finditer(r"\{", template))
        and not all(_passes(v) for v in values)
    )


def unwritten_values(source: str) -> list[int]:
    tree = ast.parse(source)
    found = {node.lineno for node in ast.walk(tree) if _unwritten_in_format(node)}  # type: ignore[attr-defined]
    for parts, between in _lines_of_text(tree):
        before = ""
        for part in parts:
            text = _text(part)
            if text is not None:
                before += text + between
                continue
            if _COMMAND.search(before) and not _passes(part):
                found.add(part.lineno)
            before += "{}" + between
    return sorted(found)


def test_every_value_in_a_printed_command_goes_through_the_writer() -> None:
    found = {
        str(path.relative_to(SRC)): lines
        for path in sorted(SRC.rglob("*.py"))
        if (lines := unwritten_values(path.read_text(encoding="utf-8")))
    }
    assert not found, f"use safe_url.path_arg or name_arg: {found}"


@pytest.mark.parametrize(
    "source",
    [
        'f"decoy scan fields {path}"',
        'print("decoy validate", filename)',
        'typer.echo("decoy run", filename)',
        'console.print(code("decoy validate"), filename)',
        '"decoy validate " + filename',
        '"decoy validate {}".format(filename)',
        'f"# `decoy show template {preset}`"',
        'print("reverse with: decoy detokenize", code(config.name), "<output> --vault", vault)',
        'f"decoy doctor {path}"',
    ],
)
def test_the_sentry_sees_a_raw_value(source: str) -> None:
    assert unwritten_values(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        'f"decoy run {path_arg(p)} --rows {ROWS}"',
        'print("decoy validate", path_arg(filename))',
        '"decoy validate {}".format(path_arg(filename))',
        'print("wrote", filename)',
        'print("reverse with: decoy detokenize", code(path_arg(name)))',
        'print(code("decoy init --preset"), "from", code("decoy list templates") + ";")',
    ],
)
def test_the_sentry_passes_what_the_writer_made(source: str) -> None:
    assert unwritten_values(source) == []
