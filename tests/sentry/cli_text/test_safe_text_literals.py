"""AC1a Q1: `SafeText.const` and `SafeText.literal_template` take a string literal only.

Python cannot prove at run time that an argument was written as a literal, so this AST walk over
`src/decoy` is the proof for the CLI, as the engine's own sentry is for the engine tree. Every
`.const` or `.literal_template` attribute counts, whatever the receiver, so an alias, an instance
and `functools.partial(SafeText.const, x)` are all seen. A first argument that is not a plain
string constant (a name, a call, an f-string, a `+` join, a conditional), a keyword-only format
and a star argument are each a finding. No baseline: the tree has zero findings.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
BUILDERS = frozenset({"const", "literal_template"})


def _is_builder(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in BUILDERS


def violations(source: str, name: str = "<scratch>") -> list[str]:
    """One `name:line: reason` per builder use that does not take a string literal first."""
    tree = ast.parse(source)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    found: list[str] = []
    for node in ast.walk(tree):
        if _is_builder(node) and id(node) not in called:
            found.append(f"{name}:{node.lineno}: builder referenced without a call")
        if not (isinstance(node, ast.Call) and _is_builder(node.func)):
            continue
        first = node.args[0] if node.args else None
        if any(isinstance(a, ast.Starred) for a in node.args) or any(
            k.arg is None for k in node.keywords
        ):
            found.append(f"{name}:{node.lineno}: star argument")
        elif first is None:
            found.append(f"{name}:{node.lineno}: text passed by keyword or missing")
        elif not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            found.append(f"{name}:{node.lineno}: first argument is not a string literal")
    return found


def test_every_call_under_src_takes_a_string_literal() -> None:
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        bad += violations(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
    assert bad == []


@pytest.mark.parametrize(
    "call",
    [
        'SafeText.const(f"value {name}")',
        "SafeText.const(name)",
        'SafeText.const("a" + name)',
        "SafeText.const(str(exc))",
        'SafeText.const(name if flag else "lit")',
        'SafeText.const(text="lit")',
        'SafeText.literal_template(fmt="lit {x}")',
        'SafeText.const(*["lit"])',
        'SafeText.const(**{"text": "lit"})',
        "make = SafeText.const",
        "from decoy_engine.safe_output import SafeText as Renamed\nRenamed.const(name)",
        "Text = SafeText\nText.const(name)",
        'label = SafeText.const("ready")\nlabel.const(name)',
        "import functools\nfunctools.partial(SafeText.const, name)()",
        "SafeText.literal_template(name, texts={})",
    ],
)
def test_a_non_literal_spelling_is_flagged_in_a_scratch_module(call: str) -> None:
    assert violations(call + "\n")


@pytest.mark.parametrize(
    "call",
    [
        'SafeText.const("plain text")',
        'SafeText.const("one " "two")',
        'SafeText.literal_template("at {name} done", names={"name": value})',
        'SafeText.literal_template("plain", names=None)',
        "part.clipped(limit)",
    ],
)
def test_a_plain_literal_is_clean_in_a_scratch_module(call: str) -> None:
    assert violations(call + "\n") == []
