"""G-ONE-TOKEN-KIND: the printed run token is classified and resolved by the run resolver only.

`token_kind` in `cli/io/_pipelines.py` is the one place that decides path or name; a second
function that tests `looks_like_path` and `isfile` together is a third copy of the rule (the
two earlier fixes of RDOC-B4 each lacked a rule the real resolver had). `run_reference` keeps no
rules: it calls `resolve_token` and names no project or name predicate.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"
PIPELINES = SRC / "cli" / "io" / "_pipelines.py"
BANNED_IN_RUN_REFERENCE = {"find_project", "looks_like_path", "is_valid_name", "isfile"}


def _functions(tree: ast.AST):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _called(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fn = sub.func
            names.add(fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", ""))
    return names


def _is_path_or_name(node: ast.AST) -> bool:
    # The rule itself is "looks like a path OR is an existing file". Other questions that use both
    # calls under `and` (an existing data file given as a token) are not a copy of it.
    if not (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)):
        return False
    return {"looks_like_path", "isfile"} <= _called(node)


def _predicate_copies(tree: ast.AST) -> list[str]:
    return [f.name for f in _functions(tree) if any(_is_path_or_name(n) for n in ast.walk(f))]


def test_only_token_kind_decides_path_or_name() -> None:
    copies = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for name in _predicate_copies(ast.parse(path.read_text(encoding="utf-8"))):
            if (rel, name) != ("cli/io/_pipelines.py", "token_kind"):
                copies.append(f"{rel}:{name}")
    assert copies == []


def test_the_predicate_scan_sees_a_copy() -> None:
    tree = ast.parse("def mine(x):\n    return looks_like_path(x) or os.path.isfile(x)\n")
    assert _predicate_copies(tree) == ["mine"]


def test_an_existing_file_check_under_and_is_not_a_copy() -> None:
    src = "def data(x):\n    return (x.endswith('.csv') or looks_like_path(x)) and os.path.isfile(x)\n"
    tree = ast.parse(src)
    assert _predicate_copies(tree) == []


def test_run_reference_asks_the_resolver_and_holds_no_rule() -> None:
    tree = ast.parse(PIPELINES.read_text(encoding="utf-8"))
    (fn,) = [f for f in _functions(tree) if f.name == "run_reference"]
    calls = _called(fn)
    assert "resolve_token" in calls and "token_kind" in calls
    assert not calls & BANNED_IN_RUN_REFERENCE
