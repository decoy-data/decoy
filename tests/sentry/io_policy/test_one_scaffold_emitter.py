"""G-ONE-EMITTER: `project/_columns.py` is the one writer of the scan scaffold's YAML text.

Scope: `src/decoy/cli/init.py` and `src/decoy/cli/project/`. Outside `project/_columns.py`, these
fail: a call to `yaml.safe_dump`, `yaml.dump` or `decoy.lang.emit_yaml` (direct, aliased import,
module-qualified), and a string constant that holds `version: 2` or a line starting `tables:`
(docstrings are skipped). Two emitters would let the scaffold's comments, quoting and block order
drift apart. `cli/gen/_scaffold.py` (a generate config) and `cli/demo.py` (the demo config) are out
of scope by path.

Named limits: a call through a runtime-bound name, YAML built by `str.join` of fragments that
each avoid the two markers, and a dump through a helper outside the scope.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry.io_policy._calls import call_sites

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "src" / "decoy" / "cli"
OWNER = "project/_columns.py"
DUMPS = frozenset({"safe_dump", "dump"})


def _is_emit(module: str, member: str) -> bool:
    if module == "yaml" and member in DUMPS:
        return True
    return member == "emit_yaml" and module.split(".")[0] == "decoy"


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def findings(source: str) -> list[str]:
    """What a module outside the owner may not hold, as `line N: what`."""
    out = [
        f"line {line}: yaml dump call" for line, _s in call_sites(source, qualified_match=_is_emit)
    ]
    tree = ast.parse(source)
    skip = _docstrings(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in skip:
            continue
        text = node.value
        if "version: 2" in text or any(line.startswith("tables:") for line in text.splitlines()):
            out.append(f"line {node.lineno}: pipeline YAML text")
    return out


def in_scope() -> list[Path]:
    files = [CLI / "init.py", *sorted((CLI / "project").rglob("*.py"))]
    return [p for p in files if p.relative_to(CLI).as_posix() != OWNER]


def test_no_yaml_emitter_outside_the_owner() -> None:
    bad = {
        p.relative_to(CLI).as_posix(): found
        for p in in_scope()
        if (found := findings(p.read_text(encoding="utf-8")))
    }
    assert bad == {}


def test_the_owner_exists_and_is_the_emitter() -> None:
    owner = (CLI / OWNER).read_text(encoding="utf-8")
    assert findings(owner), "the owner no longer emits; move the guard with it"


# -- self-tests: each shape is found, a docstring is not -----------------------------------------

SEEDED = {
    "yaml.safe_dump": "import yaml\ndef f(d):\n    return yaml.safe_dump(d)\n",
    "yaml.dump": "import yaml\ndef f(d):\n    return yaml.dump(d)\n",
    "alias import": "from yaml import safe_dump as d\ndef f(x):\n    return d(x)\n",
    "module alias": "import yaml as y\ndef f(x):\n    return y.safe_dump(x)\n",
    "emit_yaml": "from decoy.lang import emit_yaml\ndef f(x):\n    return emit_yaml(x)\n",
    "version text": "def f():\n    return 'version: 2\\n'\n",
    "tables line": "def f():\n    return 'a\\ntables:\\n  - x'\n",
    "tables in f-string": "def f(n):\n    return f'tables:\\n  - name: {n}'\n",
}


@pytest.mark.parametrize("source", SEEDED.values(), ids=SEEDED.keys())
def test_each_shape_is_found(source: str) -> None:
    assert findings(source)


def test_a_docstring_and_unrelated_text_are_not_findings() -> None:
    assert findings('"""Writes `version: 2` and tables:."""\ndef f():\n    """tables:"""\n') == []
    assert findings("def f():\n    return 'a table: x'\n") == []
