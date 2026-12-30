"""A warning of the package never prints the caller's source line, which can hold a key or a cell.

Python prints the line that `stacklevel` points at. So every warning goes through `decoy.api._warn`,
which points at the package itself.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest
from tests.keyed_secret import TEST_MASK_SECRET

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy"
OWNER = ("api.py", "_warn")
CELL = "731946"
SCRIPT = """
import dataclasses
import pandas as pd
import decoy, decoy.api

keyed = {{"strategy": "hash", "namespace": "k"}}
config = {{
    "version": 2,
    "global_settings": {{"mask_secret_ref": "env:DECOY_MASK_SECRET"}},
    "tables": [{{"name": n, "columns": [{{"name": "cust_id", **keyed}}]}} for n in ("a", "b")],
    "targets": {{n: {{"type": "file", "format": "csv", "path": f"{{n}}.csv"}} for n in ("a", "b")}},
}}
if {broken}:
    real = decoy.api._native_gate.pre_execution_gate
    decoy.api._native_gate.pre_execution_gate = lambda **k: dataclasses.replace(
        real(**k), warn_message="the companion is broken"
    )
    config["tables"].pop()
    config["targets"].pop("b")
    decoy.mask({{"a": pd.DataFrame({{"cust_id": [{cell}]}})}}, config, native=False)
else:
    decoy.mask({{"a": pd.DataFrame({{"cust_id": [{cell}]}}), "b": pd.DataFrame({{"cust_id": ["x"]}})}}, config, native=False)
"""


@pytest.mark.parametrize(
    ("broken", "said"),
    [
        (False, "UserWarning: namespace_key_types_differ: column cust_id"),
        (True, "companion is broken"),
    ],
)
def test_the_callers_line_is_not_printed(
    broken: bool, said: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    script = tmp_path / "job.py"
    script.write_text(SCRIPT.format(broken=broken, cell=CELL), encoding="utf-8")
    ran = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, cwd=tmp_path, check=False
    )
    assert ran.returncode == 0, ran.stderr[-800:]
    assert said in ran.stderr
    assert CELL not in ran.stderr and "job.py" not in ran.stderr


def warn_calls(code: str) -> list[str]:
    """The function around each call of `warnings.warn` or `warnings.warn_explicit`, under any
    imported name."""
    tree = ast.parse(code)
    modules, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name == "warnings"}
        elif isinstance(node, ast.ImportFrom) and node.module == "warnings":
            names |= {a.asname or a.name for a in node.names if a.name.startswith("warn")}
    found: list[str] = []

    def visit(node: ast.AST, inside: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside = node.name
        if isinstance(node, ast.Attribute) and node.attr.startswith("warn"):
            if isinstance(node.value, ast.Name) and node.value.id in modules:
                found.append(inside)
        elif isinstance(node, ast.Name) and node.id in names:
            found.append(inside)
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, "")
    return found


def test_only_the_helper_warns() -> None:
    found = [
        (path.relative_to(SRC).as_posix(), inside)
        for path in sorted(SRC.rglob("*.py"))
        for inside in warn_calls(path.read_text(encoding="utf-8"))
    ]
    assert found == [OWNER]


@pytest.mark.parametrize(
    "code",
    [
        "import warnings\ndef f():\n    warnings.warn('x', stacklevel=2)\n",
        "import warnings as w\ndef f():\n    w.warn_explicit('x', UserWarning, 'f', 1)\n",
        "from warnings import warn as say\ndef f():\n    say('x')\n",
        "import warnings\ndef f():\n    return warnings.warn\n",
    ],
)
def test_each_spelling_is_found(code: str) -> None:
    assert warn_calls(code) == ["f"]


def test_other_names_are_clean() -> None:
    code = (
        "import warnings\nfrom decoy.ui.theme import warn\nwarn('x')\nwarnings.catch_warnings()\n"
    )
    assert warn_calls(code) == []
