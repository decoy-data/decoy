"""AC1d: only `gate/_place.py` reads an exception's `.path`; every other site hands it to it.

The engine's `path` is a dotted string that can carry a config value. `config_place` walks it
against the config and keeps only allowed tokens, so a site that reads `.path` for any other use
(a message, a location field, a log) can print a value. This walk covers `src/decoy/cli` and
`src/decoy/ci`. A name bound by `except ... as x` may be read as `x.path` or `getattr(x, "path")`
only as the first argument of `config_place(...)`. No baseline: the tree has zero findings.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
SCOPES = ("cli", "ci")
OWNER = "cli/gate/_place.py"


def _is_place_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "config_place")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "config_place")
        )
        and bool(node.args)
    )


def violations(source: str, name: str = "<scratch>") -> list[str]:
    """One `name:line: reason` per read of `.path` on an `except ... as` name outside `config_place`."""
    tree = ast.parse(source)
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    found: list[str] = []
    for handler in (n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name):
        for node in ast.walk(handler):
            read: ast.Attribute | ast.Call | None = None
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "path"
                and isinstance(node.value, ast.Name)
                and node.value.id == handler.name
            ):
                read = node
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == handler.name
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value == "path"
            ):
                read = node
            if read is None:
                continue
            parent = parents.get(id(read))
            if isinstance(parent, ast.Call) and _is_place_call(parent) and parent.args[0] is read:
                continue
            found.append(
                f"{name}:{read.lineno}: `.path` of `{handler.name}` is not an argument of config_place"
            )
    return found


def test_no_site_reads_an_exception_path_but_through_config_place() -> None:
    bad: list[str] = []
    for scope in SCOPES:
        for path in sorted((SRC / scope).rglob("*.py")):
            rel = path.relative_to(SRC).as_posix()
            if rel == OWNER:
                continue
            bad += violations(path.read_text(encoding="utf-8"), rel)
    assert bad == []


@pytest.mark.parametrize(
    "code",
    [
        "try:\n    f()\nexcept E as exc:\n    use(exc.path)\n",
        'try:\n    f()\nexcept E as exc:\n    use(getattr(exc, "path", None))\n',
        "try:\n    f()\nexcept E as exc:\n    use(config_place(raw, exc.path))\n",
        "try:\n    f()\nexcept E as exc:\n    x = exc.path or None\n",
    ],
)
def test_each_spelling_is_flagged(code: str) -> None:
    assert violations(code)


@pytest.mark.parametrize(
    "code",
    [
        "try:\n    f()\nexcept E as exc:\n    use(config_place(exc.path, raw))\n",
        'try:\n    f()\nexcept E as exc:\n    use(config_place(getattr(exc, "path", None), raw))\n',
        "use(item.path)\n",
    ],
)
def test_the_routed_spelling_is_clean(code: str) -> None:
    assert violations(code) == []
