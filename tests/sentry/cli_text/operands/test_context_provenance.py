"""Error context keys and owned words come from literals and registries, never the command line.

`error_context(...)` takes its keys as keyword names, so a key is a source literal. A `**spread`
would let a dynamic mapping supply keys, so none is allowed in a call. `operands.owned(x)` marks a
word a registry returned; passing a function's own parameter would let the caller choose the word,
so a bare parameter name is refused there.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[4] / "src" / "decoy"


def spread_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of `error_context` with a `**` spread."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "error_context"
            and any(kw.arg is None for kw in node.keywords)
        ):
            found.append(f"{name}:{node.lineno}: error_context call with a ** spread")
    return found


def owned_parameter_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of `owned(...)` whose argument is a bare parameter of the enclosing function."""
    found: list[str] = []
    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
        params = {a.arg for a in (*fn.args.args, *fn.args.kwonlyargs)}
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, (ast.Name, ast.Attribute))
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "owned"
                and node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in params
            ):
                found.append(f"{name}:{node.lineno}: owned() of a parameter")
    return found


def _scan(rule) -> list[str]:  # type: ignore[no-untyped-def]
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        bad += rule(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    return bad


def test_no_error_context_call_spreads_a_mapping() -> None:
    assert _scan(spread_calls) == []


def test_owned_never_wraps_a_function_parameter() -> None:
    assert _scan(owned_parameter_calls) == []


@pytest.mark.parametrize(
    "code",
    ["x = error_context(a=1, **other)\n", "x = error_context(**{'k': 1})\n"],
)
def test_each_spread_spelling_is_flagged(code: str) -> None:
    assert spread_calls(code)


def test_a_spread_free_call_is_clean() -> None:
    assert spread_calls("x = error_context(a=1, b=token_text('c'))\n") == []


def test_owned_of_a_parameter_is_flagged() -> None:
    assert owned_parameter_calls("def f(name):\n    return operands.owned(name)\n")
    assert owned_parameter_calls("def f(name):\n    return owned(name)\n")
    assert owned_parameter_calls("def f(xs):\n    return [owned(x) for x in xs]\n") == []
