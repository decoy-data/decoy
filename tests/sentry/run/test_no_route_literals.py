"""ROA C1: the CLI builds no route label or native state of its own.

The engine's `route_summary` owns the route and backend words (engine #1095, #1102). A CLI
module that spells a route or backend word as a string constant, or reads the engine's
`execution_mode` key, is deciding what the card and `--json` say a second time, so the two can
disagree. The scan covers `_native_gate.py`, `api.py` and `cli/run/`; it flags every string
constant that is exactly a route or backend word, and every string that names `execution_mode`
(a direct read, an alias or a `.get`).

Named limit: a word assembled from parts at run time is invisible. A literal that is not a label
(an argument value, a flag) goes in `ALLOWED` with the reason beside it.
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
# (relative path, word) -> why the constant is not a label.
ALLOWED: dict[tuple[str, str], str] = {
    ("_native_gate.py", "chunked"): "key of the fixed refusal sentences, not a label",
    ("cli/run/_flow.py", "chunked"): "the keyword the `--chunked` flag forwards under",
}


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def violations(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    skip = _docstring_ids(tree)
    # `execution_mode="stream"` is the request the CLI sends to `run_pipeline`, not a read of the result.
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, val in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == KEY
                    and isinstance(val, ast.Constant)
                    and val.value == "stream"
                ):
                    skip.add(id(key))
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in skip:
            continue
        value = node.value
        if value in WORDS and (rel, value) not in ALLOWED:
            found.append(f"{rel}:{node.lineno}: route word {value!r} built in the CLI")
        elif KEY in value:
            found.append(f"{rel}:{node.lineno}: reads {KEY} instead of route_summary")
    return found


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
    assert violations(
        'def f():\n    return "full_frame (python)".split()[0] == "chunked"\n', "x.py"
    )
    assert violations('label = "chunked"\n', "x.py")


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
