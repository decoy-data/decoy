"""CSV-WRITE-FAST structure guards on the syntax tree.

1. `write_targets` runs `preflight_csv_targets` before its target loop, so no directory is
   made and no file is staged before every resident CSV schema passed `check_csv_types`.
2. `_write_csv` feeds `write_batch` only through `table.to_batches(max_chunksize=...)`.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
TARGETS = SRC / "cli" / "io" / "_targets.py"


def _func(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"no function {name}")


def _calls(node: ast.AST) -> list[tuple[str, int]]:
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            out.append((f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""), n.lineno))
    return out


def preflight_before_loop(source: str) -> bool:
    """True when `write_targets` calls the preflight before its first `for` statement."""
    func = _func(ast.parse(source), "write_targets")
    pre = [
        n.lineno
        for n in ast.walk(func)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "preflight_csv_targets"
    ]
    loops = [n.lineno for n in ast.walk(func) if isinstance(n, ast.For)]
    return bool(pre) and bool(loops) and min(pre) < min(loops)


def test_the_resident_preflight_runs_before_the_target_loop() -> None:
    assert preflight_before_loop(TARGETS.read_text(encoding="utf-8"))


def test_moving_the_preflight_below_the_loop_is_red() -> None:
    seeded = (
        "def write_targets(c, o):\n    for t in c:\n        pass\n    preflight_csv_targets(c, o)\n"
    )
    assert not preflight_before_loop(seeded)
    assert not preflight_before_loop("def write_targets(c, o):\n    for t in c:\n        pass\n")


def _write_csv_uses_bounded_batches(source: str) -> bool:
    func = _func(ast.parse(source), "_write_csv")
    for n in ast.walk(func):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "to_batches":
            return any(k.arg == "max_chunksize" for k in n.keywords)
    return False


def test_write_csv_bounds_every_batch_and_never_writes_a_whole_table() -> None:
    source = TARGETS.read_text(encoding="utf-8")
    assert _write_csv_uses_bounded_batches(source)
    func = _func(ast.parse(source), "_write_csv")
    assert "write_table" not in {n for n, _l in _calls(func)}
    assert not _write_csv_uses_bounded_batches(
        "def _write_csv(t, w):\n    for b in t.to_batches():\n        w.write_batch(b)\n"
    )
