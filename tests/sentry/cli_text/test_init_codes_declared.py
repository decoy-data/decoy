"""G-INIT-CODES: every `init.*` reason code is declared once, in `cli/project/_init_errors.py`.

An init refusal code that a module writes as a literal can drift from the one the docs and the
`--json` envelope promise. The check walks every module under `src/decoy/cli` with `ast` and
fails on any string constant shaped like an init code (`init.` plus lowercase words) outside the
declaring module, and on a code the declaring module holds twice.

Named limits: a code built from parts at run time, and a code in a comment or docstring (a
docstring is a long text, never the exact shape).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "src" / "decoy" / "cli"
DECLARING = "project/_init_errors.py"
CODE = re.compile(r"init\.[a-z][a-z_]*")


def literals(source: str) -> list[tuple[int, str]]:
    """Each init-code-shaped string constant, with its line."""
    return [
        (n.lineno, n.value)
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and CODE.fullmatch(n.value)
    ]


def test_no_init_code_literal_outside_the_declaring_module() -> None:
    stray = {
        rel: found
        for p in sorted(CLI.rglob("*.py"))
        if (rel := p.relative_to(CLI).as_posix()) != DECLARING
        if (found := literals(p.read_text(encoding="utf-8")))
    }
    assert stray == {}


def test_each_code_is_declared_once() -> None:
    values = [v for _line, v in literals((CLI / DECLARING).read_text(encoding="utf-8"))]
    assert values
    assert len(values) == len(set(values))


@pytest.mark.parametrize(
    "source",
    [
        "def f(state):\n    refuse(state, 'x', code='init.output_exists')\n",
        "CODE = 'init.unsafe_name'\n",
        "problem = ('x', 'init.header_suspect', 1)\n",
    ],
    ids=["keyword", "assignment", "tuple"],
)
def test_the_scan_finds_a_seeded_literal(source: str) -> None:
    assert literals(source)


def test_the_scan_ignores_other_text() -> None:
    assert literals("a = 'init.'\nb = 'say init.output_exists now'\nc = 'xinit.a'\n") == []
