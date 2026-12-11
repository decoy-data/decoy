"""G-STRATEGY-LITERAL: no table of strategy names under `src/decoy/cli/`.

The engine picks the per-column strategy (`starter_config`); a CLI table that maps columns to
strategy names is a second decision point that drifts from it. The sentry walks every module under
`src/decoy/cli/` with `ast`. For each container literal (dict, tuple, list, set, `frozenset(...)`
call) it collects the catalog strategy names (`strategy_catalog()`) found as:

1. a string constant that is a dict key;
2. a string constant that is a dict value or a container item;
3. the constant of a `strategy=` keyword in any call inside the container;
4. the constant of a `strategy` key in a nested dict literal.

A container with two or more distinct names fails, reported once at its outermost matching
container. `cli/demo.py` is out of scope by path (the demo config is a fixed sample). The sites
that exist today sit in the shrink-only `strategy-literal-allow` baseline with their name count as
a ceiling; the ratchet compares keys only, so this test also fails when a site holds more names
than its ceiling.

Named limits: a name built at run time, a table split across several one-name containers, and a
catalog name written in a non-literal form.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from decoy_engine import strategy_catalog
from tests.sentry._ratchet import load_allowlist

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "src" / "decoy" / "cli"
OUT_OF_SCOPE = frozenset({"cli/demo.py"})
ALLOWED: dict[str, dict] = load_allowlist("strategy-literal-allow")
_CONTAINERS = (ast.Dict, ast.Tuple, ast.List, ast.Set)


def _is_container(node: ast.AST) -> bool:
    if isinstance(node, _CONTAINERS):
        return True
    return isinstance(node, ast.Call) and getattr(node.func, "id", None) == "frozenset"


def _const(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _names_in(container: ast.AST, catalog: frozenset[str]) -> set[str]:
    """Catalog names held anywhere inside `container`, by the four shapes."""
    found: set[str] = set()
    for node in ast.walk(container):
        values: list[ast.AST | None] = []
        if isinstance(node, ast.Dict):
            values += [*node.keys, *node.values]  # shapes 1, 2 and 4 (a `strategy` key's value)
        elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            values += node.elts  # shape 2
        elif isinstance(node, ast.Call):
            values += [k.value for k in node.keywords if k.arg == "strategy"]  # shape 3
        found |= {s for s in map(_const, values) if s in catalog}
    return found


def _label(parent: ast.AST | None, scope: str, line: int) -> str:
    if isinstance(parent, ast.Assign) and isinstance(parent.targets[0], ast.Name):
        return parent.targets[0].id
    if isinstance(parent, ast.AnnAssign) and isinstance(parent.target, ast.Name):
        return parent.target.id
    return f"{scope}:{line}"


def site_counts(source: str, catalog: frozenset[str]) -> dict[str, int]:
    """`{site: distinct strategy names}` for each outermost container with two or more names."""
    hits: dict[str, int] = {}

    def visit(node: ast.AST, parent: ast.AST | None, scope: str) -> None:
        inner = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        scope = inner if inner and scope == "<module>" else scope
        if _is_container(node):
            names = _names_in(node, catalog)
            if len(names) >= 2:
                hits[_label(parent, scope, node.lineno)] = len(names)
                return
        for child in ast.iter_child_nodes(node):
            visit(child, node, scope)

    visit(ast.parse(source), None, "<module>")
    return hits


def live_sites(catalog: frozenset[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(CLI.rglob("*.py")):
        rel = f"cli/{path.relative_to(CLI).as_posix()}"
        if rel in OUT_OF_SCOPE:
            continue
        for site, count in site_counts(path.read_text(encoding="utf-8"), catalog).items():
            found[f"{rel}::{site}"] = count
    return found


@pytest.fixture(scope="module")
def catalog() -> frozenset[str]:
    return frozenset(info.name for info in strategy_catalog())


def test_no_strategy_table_outside_the_baseline(catalog: frozenset[str]) -> None:
    stray = sorted(set(live_sites(catalog)) - set(ALLOWED))
    assert stray == []


def test_a_baselined_site_never_holds_more_names_than_its_ceiling(
    catalog: frozenset[str],
) -> None:
    live = live_sites(catalog)
    over = sorted(k for k, n in live.items() if k in ALLOWED and n > ALLOWED[k]["max"])
    assert over == []


def test_every_baseline_entry_is_still_live(catalog: frozenset[str]) -> None:
    assert sorted(set(ALLOWED) - set(live_sites(catalog))) == []


def test_the_baseline_holds_only_the_two_existing_sites() -> None:
    assert set(ALLOWED) == {"cli/completers.py::TRANSFORM_IDS", "cli/explain.py::_STRATEGY_NOTES"}
    assert all(len(e["reason"]) >= 15 for e in ALLOWED.values())


def test_the_old_inference_table_is_gone() -> None:
    assert not (CLI / "_init_inference.py").exists()


# -- self-tests: each shape is found, a single name is not ---------------------------------------

CATALOG = frozenset({"hash", "redact", "faker", "fpe"})
SHAPES = {
    "dict key": "T = {'hash': 1, 'redact': 2}\n",
    "dict value": "T = {'a': 'hash', 'b': 'redact'}\n",
    "tuple item": "T = ('hash', 'faker')\n",
    "set item": "T = {'hash', 'faker'}\n",
    "frozenset call": "T = frozenset({'hash', 'faker'})\n",
    "strategy keyword": "T = {'a': make(strategy='hash'), 'b': make(strategy='fpe')}\n",
    "nested strategy key": "T = [{'strategy': 'hash'}, {'strategy': 'redact'}]\n",
    "inside a function": "def f():\n    return ['hash', 'fpe']\n",
}


@pytest.mark.parametrize("source", SHAPES.values(), ids=SHAPES.keys())
def test_each_shape_is_found(source: str) -> None:
    assert site_counts(source, CATALOG)


def test_a_single_name_and_a_non_catalog_pair_are_not_a_table() -> None:
    assert site_counts("T = ('hash', 'other')\n", CATALOG) == {}
    assert site_counts("T = {'hash': 1}\n", CATALOG) == {}


def test_a_nested_table_is_reported_once_at_the_outer_container() -> None:
    assert site_counts("T = {'x': ('hash', 'fpe'), 'y': ['redact']}\n", CATALOG) == {"T": 3}


def test_a_seeded_second_site_would_be_reported_by_name_and_scope() -> None:
    assert site_counts("def f():\n    return ['hash', 'fpe']\n", CATALOG) == {"f:2": 2}
