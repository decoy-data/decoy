"""AT-XB3 and AT-XB5: flag-conflict wording lives in the flag-rule table, nowhere else.

A command that checks a flag pair itself exits with its own integer (`fmt` 2, the rest 1) and
its own text. The one table `decoy.cli.usage` refuses every pair. This sentry walks `src/decoy/cli`
with `ast` and fails on a string that reads like a conflict message outside `cli/usage/` and the
help text of an option.

Covered string shapes: plain string constants, implicit concatenation (one `Constant` after
parsing) and the literal parts of f-strings (`ast.JoinedStr`). Not covered: a string built at run
time with `+` or `.format` on variables; a conflict spelled in other words.

Text for people is skipped: a docstring, a `help=`, `epilog=`, `summary=` or `body=` argument
(the `explain` topics) and a constant named `*_EPILOG` or `*_HELP`.

This test finds conflict wording only. Some argv-only refusals in handlers still exit 1 and are
worded differently; a behaviour probe that runs every flag pair is the complete check.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "src" / "decoy" / "cli"
OWNER = "usage/"
WORDING = re.compile(
    r"mutually exclusive|cannot be (used|combined) with|\bneeds? --|\brequires? --"
    r"|only with --|not both",
    re.IGNORECASE,
)
_HELP_KEYWORDS = ("help", "epilog", "summary", "body")


def _help_strings(tree: ast.AST) -> set[int]:
    """Ids of string nodes passed as `help=`, `epilog=` or a docstring: text for people."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in _HELP_KEYWORDS:
            ids.update(id(n) for n in ast.walk(node.value))
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if node.value is not None and any(n.endswith(("_EPILOG", "_HELP")) for n in names):
                ids.update(id(n) for n in ast.walk(node.value))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = node.body
            if body and isinstance(body[0], ast.Expr):
                ids.update(id(n) for n in ast.walk(body[0].value))
    return ids


def _constants(tree: ast.AST) -> list[tuple[int, str]]:
    skip = _help_strings(tree)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append((node.lineno, node.value))
    return found


def conflict_sites(source: str, rel: str) -> list[str]:
    """`rel:line` of every conflict-wording string in `source` (help text and docstrings aside)."""
    if rel.startswith(OWNER):
        return []
    return [f"{rel}:{n}" for n, text in _constants(ast.parse(source)) if WORDING.search(text)]


def _live() -> set[str]:
    hits: set[str] = set()
    for path in sorted(CLI.rglob("*.py")):
        rel = path.relative_to(CLI).as_posix()
        hits.update(conflict_sites(path.read_text(encoding="utf-8"), rel))
    return hits


def test_no_conflict_wording_outside_the_flag_rule_table() -> None:
    stray = _live()
    assert stray == set(), "a flag conflict is a row in cli/usage/_flag_rules.py, not a message"


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    raise E('--a and --b are mutually exclusive.')\n",
        "def f():\n    raise E('--a cannot be combined with ' '--b')\n",
        "def f(a, b):\n    raise E(f'{a} requires --b: no')\n",
        "def f():\n    raise E('give one, not both')\n",
        "def f():\n    raise E('--a needs --b.')\n",
        "def f():\n    raise E('--a need --b first')\n",
        "def f():\n    raise E('--a require --b')\n",
        "def f():\n    raise E('--a requires --b')\n",
    ],
    ids=["plain", "implicit-concat", "fstring", "not-both", "needs", "need", "require", "requires"],
)
def test_the_scan_finds_a_seeded_conflict_message(source: str) -> None:
    assert conflict_sites(source, "cli/x.py")


def test_at_xb3_the_mutation_turns_the_guard_red() -> None:
    mutated = (
        "import typer\n"
        "def run(a, b):\n"
        "    if a and b:\n"
        "        print(f'--{a} and --{b} are mutually exclusive')\n"
        "        raise typer.Exit(code=1)\n"
    )
    assert conflict_sites(mutated, "run/_x.py")


def test_help_text_and_the_rule_module_are_not_flagged() -> None:
    help_text = "x = option(help='Mutually exclusive with --other.')\n"
    assert conflict_sites(help_text, "run/_x.py") == []
    assert conflict_sites("raise E('a is mutually exclusive')\n", "usage/_flag_rules.py") == []
