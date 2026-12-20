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


# -- locations: the lookup of a failed run's files carries no operand text ----------------------

_LOCATION_OWNER = "operands/_location.py"
_PATH_HELPERS = {"path_slot", "path_text", "shown_path"}
# The writer and the one failed-write text it uses (`write_failed_text`).
_FAILED_WRITE_FUNCTIONS = {"_write", "write_failed_text"}
_MINT_OWNERS = {"cli/run/_result.py", "ui/output.py"}
_MINTS = {"verified_payload", "verified_result"}


def location_constructions(source: str, name: str = "<scratch>") -> list[str]:
    """A `PublicLocation(...)` call outside its own module: only its factories may mint one."""
    if name == _LOCATION_OWNER:
        return []
    return [
        f"{name}:{node.lineno}: PublicLocation built outside its factories"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", "")) == "PublicLocation"
    ]


def factory_parts(source: str, name: str = "<scratch>") -> list[str]:
    """A part of a location that is neither a string literal nor `_owned_part(...)`.

    A factory that passes a config stem or a path through as a fixed part would put an operand
    in the lookup; every part is either from the closed vocabulary here or a source-owned word.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "PublicLocation"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Dict)
        ):
            continue
        for value in node.args[1].values:
            literal = isinstance(value, ast.Constant) and isinstance(value.value, str)
            owned_part = (
                isinstance(value, ast.Call) and getattr(value.func, "id", "") == "_owned_part"
            )
            if not (literal or owned_part or (isinstance(value, ast.Name) and value.id == "root")):
                found.append(f"{name}:{node.lineno}: a location part that is not owned")
    return found


def failed_write_path_helpers(source: str, name: str = "<scratch>") -> list[str]:
    """A path helper called inside `_write`, the failed-write template of the post-scan report."""
    found: list[str] = []
    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
        if fn.name not in _FAILED_WRITE_FUNCTIONS:
            continue
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", "")) in _PATH_HELPERS
            ):
                found.append(f"{name}:{node.lineno}: a path in the failed-write text")
    return found


def test_only_the_factories_build_a_location() -> None:
    assert _scan(location_constructions) == []
    assert location_constructions("PublicLocation('k', {})", "cli/run/x.py")


def test_every_location_part_is_a_literal_or_an_owned_word() -> None:
    owner = (SRC / _LOCATION_OWNER).read_text(encoding="utf-8")
    assert factory_parts(owner, _LOCATION_OWNER) == []
    seeded = "def report(stem):\n    return PublicLocation('r', {'stem': stem}, _KEY)\n"
    assert factory_parts(seeded)


def test_the_failed_report_write_names_no_path() -> None:
    real = (SRC / "cli/io/_integrity_report.py").read_text(encoding="utf-8")
    assert failed_write_path_helpers(real, "cli/io/_integrity_report.py") == []
    seeded = "def _write(path):\n    return template(paths={'path': path_slot(path)})\n"
    assert failed_write_path_helpers(seeded)


def mint_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of a result mint outside the run-result builder and its own module."""
    if name in _MINT_OWNERS:
        return []
    return [
        f"{name}:{node.lineno}: a result mint outside the run-result builder"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", "")) in _MINTS
    ]


def test_only_the_run_result_builder_mints_a_result() -> None:
    assert _scan(mint_calls) == []
    assert mint_calls("verified_payload(doc, {})", "cli/run/_errors.py")
    assert mint_calls("output.verified_result(p, s)", "cli/run/_render.py")


def test_the_failed_write_text_is_scanned_too() -> None:
    real = (SRC / "cli/io/_integrity_report.py").read_text(encoding="utf-8")
    assert "def write_failed_text" in real
    seeded = "def write_failed_text(path):\n    return template(paths={'path': path_slot(path)})\n"
    assert failed_write_path_helpers(seeded)
