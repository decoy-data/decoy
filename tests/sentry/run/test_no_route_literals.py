"""ROA C1: the CLI builds no route label or native state of its own.

The engine's `route_summary` owns the route and backend words (engine #1095, #1102). A CLI
module that spells a route or backend word as a string constant, or reads the engine's
`execution_mode` key, is deciding what the card and `--json` say a second time, so the two can
disagree. The scan covers `_native_gate.py`, `api.py` and `cli/run/`. It flags a string constant that is
exactly a route or backend word where it can reach a label or state (an f-string part, a return
value, a dict value, or a value assigned to a name or keyword called label, state or route), and
every string that names `execution_mode` (a direct read, an alias or a `.get`).

Named limit: a word assembled from parts at run time is invisible.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
FILES = ("_native_gate.py", "api.py")
PACKAGES = ("cli/run",)
WORDS = frozenset(
    {"full_frame", "sequential", "out_of_core", "chunked", "compiled", "pandas", "unified_slice"}
)
KEY = "execution_mode"


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _str(node: ast.AST | None) -> list[ast.Constant]:
    return [node] if isinstance(node, ast.Constant) and isinstance(node.value, str) else []


def _holds_a_label(names: list[str]) -> bool:
    return any(word in name.lower() for name in names for word in ("label", "state", "route"))


def _constants_reaching_a_label(node: ast.AST) -> list[ast.Constant]:
    if isinstance(node, ast.JoinedStr):
        return [c for part in node.values for c in _str(part)]
    if isinstance(node, ast.Return):
        return _str(node.value)
    if isinstance(node, ast.Dict):
        return [c for value in node.values for c in _str(value)]
    if isinstance(node, ast.Assign):
        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        return _str(node.value) if _holds_a_label(names) else []
    if isinstance(node, ast.AnnAssign):
        named = isinstance(node.target, ast.Name) and _holds_a_label([node.target.id])
        return _str(node.value) if named else []
    if isinstance(node, ast.keyword):
        return _str(node.value) if node.arg and _holds_a_label([node.arg]) else []
    return []


def _flows_to_a_label(tree: ast.AST) -> list[ast.Constant]:
    """String constants a route word can reach a label or state through: an f-string part, a
    `return` value, a dict value, or the value assigned to a name or keyword that holds a label,
    state or route."""
    return [c for node in ast.walk(tree) for c in _constants_reaching_a_label(node)]


def _execution_mode_reads(tree: ast.AST, skip: set[int]) -> list[ast.Constant]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and KEY in node.value
        and id(node) not in skip
        and not _is_stream_request(tree, node)
    ]


def violations(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    skip = _docstring_ids(tree)
    found = [
        f"{rel}:{node.lineno}: route word {node.value!r} built in the CLI"
        for node in _flows_to_a_label(tree)
        if id(node) not in skip and node.value in WORDS
    ]
    found += [
        f"{rel}:{node.lineno}: reads {KEY} instead of route_summary"
        for node in _execution_mode_reads(tree, skip)
    ]
    return found


def _is_stream_request(tree: ast.AST, const: ast.Constant) -> bool:
    """`{"execution_mode": "stream"}` is the request the CLI sends to `run_pipeline`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, val in zip(node.keys, node.values, strict=True):
                if key is const and isinstance(val, ast.Constant) and val.value == "stream":
                    return True
    return False


def _paths() -> list[Path]:
    paths = [SRC / name for name in FILES]
    for package in PACKAGES:
        paths.extend(sorted((SRC / package).rglob("*.py")))
    return paths


def test_cli_builds_no_route_label() -> None:
    out: list[str] = []
    for path in _paths():
        rel = path.relative_to(SRC).as_posix()
        out.extend(violations(path.read_text(encoding="utf-8"), rel))
    assert out == []


def test_seeded_route_word_is_caught() -> None:
    assert violations('def f():\n    return "chunked"\n', "x.py")
    assert violations('label = "chunked"\n', "x.py")
    assert violations('def f(x):\n    return {"label": "full_frame"}\n', "x.py")
    assert violations('def f(x):\n    return f"{x} sequential"\n', "x.py") == []


def test_seeded_direct_and_aliased_execution_mode_reads_are_caught() -> None:
    direct = 'def f(qm):\n    return qm["execution"]["execution_mode"]\n'
    aliased = 'KEY = "execution_mode"\ndef f(qm):\n    return qm["execution"][KEY]\n'
    request = 'def f():\n    return {"execution_mode": "stream"}\n'
    assert violations(request, "x.py") == []
    getter = 'def f(qm):\n    return qm.get("execution", {}).get("execution_mode")\n'
    for source in (direct, aliased, getter):
        assert violations(source, "x.py"), source


def test_a_docstring_may_name_a_word() -> None:
    assert violations('def f():\n    """chunked and full_frame"""\n', "x.py") == []
