"""Every `_rel_inputs` function that writes into a caller-given directory starts from `_fresh_dir`.

A destination that already holds files can carry yesterday's wheels, launcher or checkout into
the release. The guard reads the syntax tree: `.mkdir(` appears only in `_fresh_dir`, and a function
that writes, extracts, copies, opens a tar, or starts a tool with `--dest`, `--outdir` or `-C` calls
`_fresh_dir` too. `stage` (the stage directory is deleted and rebuilt) and `pack_stage` (one file)
are exempt by name, listed in `tests/sentry/baselines/fresh-dir-exempt.json`.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.sentry._ratchet import load_allowlist

ROOT = Path(__file__).resolve().parents[3]
SOURCES = tuple(
    ROOT / "scripts" / "release" / name for name in ("_rel_inputs.py", "_rel_signset.py")
)
EXEMPT = frozenset(load_allowlist("fresh-dir-exempt"))
WRITERS = frozenset(
    {"write_bytes", "write_text", "extractall", "extract", "copy", "copy2", "copyfile", "copytree"}
)
DEST_FLAGS = frozenset({"--dest", "--outdir", "-C"})


def _called(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            func = sub.func
            names.add(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                names.add(f"{func.value.id}.{func.attr}")
    return names


def violations(source: str) -> list[str]:
    tree = ast.parse(source)
    found: list[str] = []
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        called = _called(fn)
        if "mkdir" in called and fn.name != "_fresh_dir":
            found.append(f"{fn.name}: mkdir outside _fresh_dir")
        if fn.name in EXEMPT or "_fresh_dir" in called:
            continue
        flags = {
            c.value for c in ast.walk(fn) if isinstance(c, ast.Constant) and c.value in DEST_FLAGS
        }
        writes = called & (WRITERS | {"tarfile.open"})
        if writes or (flags and "_run_tool" in called):
            found.append(f"{fn.name}: writes without _fresh_dir ({sorted(writes | flags)})")
    return found


def test_release_inputs_write_only_into_fresh_directories() -> None:
    for source in SOURCES:
        assert violations(source.read_text(encoding="utf-8")) == [], source.name


def test_the_guard_reports_a_writer_without_the_helper() -> None:
    bad = "def put(dest, data):\n    (dest / 'x').write_bytes(data)\n"
    assert violations(bad) == ["put: writes without _fresh_dir (['write_bytes'])"]
    tool = "def build(dest):\n    _run_tool(['b', '--outdir', str(dest)])\n"
    assert violations(tool) == ["build: writes without _fresh_dir (['--outdir'])"]
    stray = "def make(dest):\n    dest.mkdir()\n    _fresh_dir(dest)\n"
    assert violations(stray) == ["make: mkdir outside _fresh_dir"]
    good = "def put(dest, data):\n    dest = _fresh_dir(dest)\n    (dest / 'x').write_bytes(data)\n"
    assert violations(good) == []
