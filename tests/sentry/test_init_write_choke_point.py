"""G-INIT-WRITE-CHOKE: `decoy init` puts bytes on disk only through `cli/project/_init_writes.py`.

That module refuses an output that is an input or a symlink before it writes. A write call in any
other init module would skip the refusal, so it fails here. Scope: the spellings a person would
write by habit (a direct write, an atomic helper, `os.replace`, `open` in a write mode).

Two more rules keep every branch on the same decisions. Existence for the overwrite decision is
read in one place, `confirm_overwrites`; an init module with its own `.exists()` (outside the
named non-output reads below) or a `confirmed_replacements` name fails. And the protected inputs
come from `protected_inputs` in every branch: a call that guards or publishes takes a plain
name, never a list written on the spot, and `init.py` builds that name only from the builder.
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


# `.exists()` reads that are not an overwrite decision: (module, enclosing function).
_EXISTS_ALLOWED = frozenset(
    {
        ("init.py", "_scaffold_from_file"),  # the source file to scan
        ("project/_scaffold.py", "_check_member_output"),  # the nearest folder that exists
        ("gen/_scaffold.py", "_new_folders"),  # folders to roll back
    }
)
# Callee name -> (positional index of `inputs`, keyword name).
_INPUT_TAKERS = {
    "guard_init_outputs": 2,
    "publish_init_files": 2,
    "check_destination": 2,
    "_write_yaml": 3,
    "scaffold_generate": None,
}


def _enclosing(tree: ast.AST) -> dict[int, str]:
    names: dict[int, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                names[id(node)] = fn.name
    return names


def overwrite_findings(source: str, module: str) -> list[str]:
    """An `.exists()` outside the allowed reads, or any `confirmed_replacements` name."""
    tree = ast.parse(source)
    where = _enclosing(tree)
    out: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "exists"
            and (module, where.get(id(node), "")) not in _EXISTS_ALLOWED
        ):
            out.append(f"line {node.lineno}: .exists() outside confirm_overwrites")
        names = {getattr(node, "id", None), getattr(node, "attr", None)}
        if "confirmed_replacements" in names:
            line = getattr(node, "lineno", 0)
            out.append(f"line {line}: confirmed_replacements recomputes the overwrite set")
    return out


def input_findings(source: str, module: str) -> list[str]:
    out: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name not in _INPUT_TAKERS:
            continue
        index = _INPUT_TAKERS[name]
        arg = next((k.value for k in node.keywords if k.arg == "inputs"), None)
        if arg is None and index is not None and len(node.args) > index:
            arg = node.args[index]
        if arg is not None and not isinstance(arg, (ast.Name, ast.Attribute)):
            out.append(f"line {node.lineno}: {name} takes a hand-built inputs list")
    if module == "init.py":
        out.extend(_init_inputs_findings(tree))
    return out


def _init_inputs_findings(tree: ast.AST) -> list[str]:
    """In init.py every `inputs` comes from `protected_inputs` and is never changed after."""
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "inputs" for t in node.targets
        ):
            called = getattr(getattr(node.value, "func", None), "id", None)
            if called != "protected_inputs":
                out.append(f"line {node.lineno}: inputs is not built by protected_inputs")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "inputs"
        ):
            out.append(f"line {node.lineno}: inputs is changed by hand")
    return out


def test_init_modules_read_existence_only_in_the_confirm_helper() -> None:
    for module in MODULES:
        text = (ROOT / module).read_text(encoding="utf-8")
        assert overwrite_findings(text, module) == [], module


def test_init_modules_take_inputs_only_from_the_one_builder() -> None:
    for module in MODULES:
        text = (ROOT / module).read_text(encoding="utf-8")
        assert input_findings(text, module) == [], module
    assert "protected_inputs(" in (ROOT / "init.py").read_text(encoding="utf-8")


def test_the_confirm_helper_is_the_one_that_reads_existence() -> None:
    text = (ROOT / "project" / "_init_writes.py").read_text(encoding="utf-8")
    assert "def confirm_overwrites" in text and "def protected_inputs" in text


def test_a_second_existence_read_is_red() -> None:
    src = "def f(p):\n    return p.exists()\n"
    assert overwrite_findings(src, "init.py") == ["line 2: .exists() outside confirm_overwrites"]
    assert overwrite_findings("def g(p):\n    confirmed_replacements([p])\n", "init.py")


def test_a_hand_built_inputs_list_is_red() -> None:
    src = "def f(s, o):\n    publish_init_files(s, o, [a], replace=r)\n    inputs = [a]\n"
    assert len(input_findings(src, "init.py")) == 2
    ok = "def f(s, o, out):\n    inputs = protected_inputs(out, [])\n    guard_init_outputs(s, o, inputs)\n"
    assert input_findings(ok, "init.py") == []
