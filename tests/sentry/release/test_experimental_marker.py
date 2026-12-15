"""Each experimental CLI object starts its docstring with `Experimental:`, and nothing else does.

The registry (`src/decoy/_stability.py`) decides which objects are experimental. This sentry
checks both ways: an experimental class or function with a plain docstring (E5), and a `def` or
`class` anywhere under `src/decoy/` that carries the marker without being experimental (E6). The
AST walk covers a `def`, `async def` or `class` at any depth whose first statement is a string
constant. A docstring assigned to `__doc__` at run time is not covered.

Also holds the `EXPERIMENTAL_COMMANDS` checks (section 5.4 of the plan): the slot is empty at
this row, so the seeded cells are the proof.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.command_tree import Cmd, commands
from tests.sentry.release._census import classify, command_findings, live

import decoy.api
from decoy._stability import EXPERIMENTAL, EXPERIMENTAL_COMMANDS, EXPERIMENTAL_MARKER

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"
NAMES = {"mask", "scan", "MaskSecretConfigError", "ConfigValidationError"}


def marked_defs(source: str, module: str) -> set[tuple[str, str]]:
    """`(module, qualname)` of every def or class whose docstring starts with the marker."""
    found: set[tuple[str, str]] = set()

    def visit(parent: ast.AST, prefix: str) -> None:
        # Every child node, not a fixed list of statement kinds: a def inside `match`, `with`,
        # `try` or any later syntax is reached by construction.
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qual = prefix + node.name
                doc = ast.get_docstring(node, clean=False)
                if doc is not None and doc.lstrip().startswith(EXPERIMENTAL_MARKER):
                    found.add((module, qual))
                nested = ".<locals>." if not isinstance(node, ast.ClassDef) else "."
                visit(node, qual + nested)
            else:
                visit(node, prefix)

    visit(ast.parse(source), "")
    return found


def module_name(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


# Engine classes re-exported from decoy.api. Their docstrings belong to the engine, so they
# carry no CLI marker. Each one is named here on purpose; a new re-export fails below.
ENGINE_REEXPORTS = frozenset({"PreScanWarning", "PreScanBlockedError", "PreScanFailedError"})


def all_experimental_names() -> list[str]:
    tiers, _ = classify(live()[0])
    return [n for (m, n), t in tiers.items() if m == "decoy.api" and t == EXPERIMENTAL]


def experimental_objects() -> list[object]:
    return [getattr(decoy.api, n) for n in all_experimental_names() if n not in ENGINE_REEXPORTS]


def test_the_engine_reexports_are_exactly_the_foreign_experimental_names() -> None:
    foreign = {
        n
        for n in all_experimental_names()
        if not getattr(getattr(decoy.api, n), "__module__", "").startswith("decoy.")
    }
    assert foreign == ENGINE_REEXPORTS


def marker_findings(objs: list[object]) -> list[str]:
    return [
        f"{o.__qualname__}: experimental without the marker"  # type: ignore[attr-defined]
        for o in objs
        if not (o.__doc__ or "").lstrip().startswith(EXPERIMENTAL_MARKER)
    ]


def test_every_experimental_object_starts_with_the_marker() -> None:
    objs = experimental_objects()
    assert len(objs) == 5
    assert marker_findings(objs) == []


def test_the_marker_is_on_no_other_definition() -> None:
    allowed = {
        (o.__module__, o.__qualname__)  # type: ignore[attr-defined]
        for o in experimental_objects()
    }
    found: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        found |= marked_defs(path.read_text(encoding="utf-8"), module_name(path))
    assert found == allowed


def test_the_api_module_docstring_names_every_experimental_object() -> None:
    doc = decoy.api.__doc__ or ""
    assert doc.lstrip().startswith(EXPERIMENTAL_MARKER)
    for name in [*NAMES, "UnsupportedCloudEndpointError", *sorted(ENGINE_REEXPORTS)]:
        assert name in doc


def test_a_plain_docstring_on_an_experimental_object_is_found() -> None:
    def seeded() -> None:
        """Plain."""

    found = marker_findings([seeded])
    assert len(found) == 1
    assert found[0].endswith("seeded: experimental without the marker")


def test_the_walk_finds_a_marker_on_a_nested_method_and_an_async_def() -> None:
    source = (
        "class A:\n"
        "    def m(self):\n"
        '        """Experimental: x."""\n'
        "async def f():\n"
        '    """Experimental: y."""\n'
        "def g():\n"
        '    """Plain."""\n'
    )
    assert marked_defs(source, "seed") == {("seed", "A.m"), ("seed", "f")}


def test_the_walk_finds_a_marker_on_a_def_inside_a_match_case() -> None:
    source = (
        "def f(x):\n"
        "    match x:\n"
        "        case 1:\n"
        "            def inner():\n"
        '                """Experimental: hidden in a case."""\n'
        "        case _:\n"
        "            with ctx():\n"
        "                class K:\n"
        '                    """Experimental: k."""\n'
    )
    assert marked_defs(source, "seed") == {("seed", "f.<locals>.inner"), ("seed", "f.<locals>.K")}


def test_a_marked_docstring_on_a_frozen_function_is_found() -> None:
    source = 'def exit_code_for():\n    """Experimental: wrongly marked."""\n'
    assert marked_defs(source, "decoy.cli.exit_codes") == {
        ("decoy.cli.exit_codes", "exit_code_for")
    }


def _cmd(path: str, help_text: str, *, hidden: bool = False) -> Cmd:
    return Cmd(tuple(path.split()), SimpleNamespace(help=help_text), False, hidden)


class TestExperimentalCommands:
    def test_the_slot_is_empty_and_matches_the_live_tree(self) -> None:
        assert EXPERIMENTAL_COMMANDS == ()
        assert command_findings(EXPERIMENTAL_COMMANDS, commands(), EXPERIMENTAL_MARKER) == []

    def test_a_listed_command_that_does_not_exist(self) -> None:
        found = command_findings(["library"], [_cmd("run", "Run.")], EXPERIMENTAL_MARKER)
        assert found == ["library: stale row"]

    def test_a_listed_command_whose_help_lacks_the_marker(self) -> None:
        found = command_findings(["library"], [_cmd("library", "Plain.")], EXPERIMENTAL_MARKER)
        assert found == ["library: help text lacks the marker"]

    def test_a_visible_marked_command_that_is_not_listed(self) -> None:
        cmds = [_cmd("library", "Experimental: records.")]
        assert command_findings([], cmds, EXPERIMENTAL_MARKER) == ["library: marked but not listed"]

    def test_a_hidden_marked_command_is_not_listed(self) -> None:
        cmds = [_cmd("_x", "Experimental: records.", hidden=True)]
        assert command_findings([], cmds, EXPERIMENTAL_MARKER) == []


@pytest.mark.parametrize("name", sorted(NAMES))
def test_each_named_object_is_in_the_experimental_set(name: str) -> None:
    assert name in {o.__name__ for o in experimental_objects()}  # type: ignore[attr-defined]
