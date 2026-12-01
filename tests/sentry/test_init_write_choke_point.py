"""G-INIT-WRITE-CHOKE: `decoy init` puts bytes on disk only through `cli/project/_init_writes.py`.

That module refuses an output that is an input or a symlink before it writes. A write call in any
other init module would skip the refusal, so it fails here. Scope: the spellings a person would
write by habit (a direct write, an atomic helper, `os.replace`, `open` in a write mode).
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "decoy" / "cli"
MODULES = (
    "init.py",
    "project/_scan_scaffold.py",
    "project/_scaffold.py",
    "gen/_scaffold.py",
)
_WRITERS = frozenset(
    {
        "write_text",
        "write_bytes",
        "write_local_target",
        "write_atomic",
        "publish_local_targets",
        "replace",
    }
)


def _opens_for_writing(call: ast.Call, is_method: bool) -> bool:
    """`open(p, "w")`, `open(p, mode="w")`, `path.open("w")` and `path.open(mode="w")`."""
    index = 0 if is_method else 1
    positional = call.args[index] if len(call.args) > index else None
    keyword = next((k.value for k in call.keywords if k.arg == "mode"), None)
    return any(
        isinstance(mode, ast.Constant) and set(str(mode.value)) & set("wax+")
        for mode in (positional, keyword)
    )


def findings(source: str) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "replace" and not (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
        ):
            continue  # `str.replace`, `dataclasses.replace`
        if name in _WRITERS:
            out.append(f"line {node.lineno}: {name} writes outside publish_init_files")
        elif name == "open" and _opens_for_writing(node, isinstance(func, ast.Attribute)):
            out.append(f"line {node.lineno}: open for writing outside publish_init_files")
    return out


def test_init_modules_write_only_through_the_choke_point() -> None:
    for module in MODULES:
        assert findings((ROOT / module).read_text(encoding="utf-8")) == [], module


def test_the_choke_point_module_is_the_one_that_publishes() -> None:
    text = (ROOT / "project" / "_init_writes.py").read_text(encoding="utf-8")
    assert "publish_local_targets" in text and "guard_init_outputs(" in text


def test_a_direct_write_is_red() -> None:
    assert findings("def f(p, d):\n    p.write_text(d)\n") == [
        "line 2: write_text writes outside publish_init_files"
    ]


def test_an_os_replace_and_an_open_for_writing_are_red() -> None:
    src = "def f(a, b):\n    os.replace(a, b)\n    open(a, 'w')\n    a.open(mode='a')\n"
    assert len(findings(src)) == 3


def test_a_read_and_a_string_replace_are_green() -> None:
    assert findings("def f(p):\n    p.read_text()\n    s.replace('a', 'b')\n    open(p)\n") == []
