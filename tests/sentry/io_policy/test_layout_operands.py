"""G-ONE-LAYOUT-OPERAND: a layout refusal names a place only through a typed operand.

A descriptor slot takes a `Phrase`, a `Loc`, a path, a count or typed text. A plain `str` is a
sink miss, so the class "CLI prose or a user key reaches the path rule" cannot come back. Three
checks hold that in place:

- no call of a registry descriptor (`X.error`, `X.message`, `X.warning`) passes a string literal,
  an f-string, a `%` or `+` join or a `.format` call as an operand;
- `RawPath` is built at exactly the listed sites, each a path the user typed (a pipeline path, an
  output path, a claim file), never a table key or a config name;
- the registry reaches `path_slot` from one place only, the `os.PathLike` branch of `_where`.

Named limit: a plain `str` held in a variable is stopped by the type check and the run-time sink
miss, not by this sentry.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy.cli.io._layout_errors as registry

ROOT = Path(__file__).resolve().parents[3] / "src" / "decoy"
REGISTRY = "cli/io/_layout_errors.py"
_VERBS = {"error", "message", "warning"}
# A keyword that picks a fixed sentence (`rule="key"`), not text that is shown.
_MODES = {"rule"}
# (file, enclosing function) for each place that builds a `RawPath`.
RAW_PATH_SITES = {
    ("cli/io/_layout.py", "pipeline_name_for"),
    ("cli/io/_layout.py", "open"),
    ("cli/io/_layout.py", "place_target"),
    ("cli/io/_pipelines.py", "_by_path"),
    ("cli/io/_placement.py", "layout_issues"),
}
RAW_PATH_COUNT = 6
DESCRIPTORS = {n for n, v in vars(registry).items() if isinstance(v, registry.Descriptor)}


def _is_prose(node: ast.expr) -> bool:
    if isinstance(node, (ast.JoinedStr,)):
        return True
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return _is_prose(node.left) or _is_prose(node.right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr == "format"
    return False


def prose_operands(source: str, rel: str, names: set[str] | None = None) -> list[str]:
    """`file:line` of each descriptor call that passes prose as an operand."""
    known = DESCRIPTORS if names is None else names
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner = node.func.value
        if node.func.attr in _VERBS and isinstance(owner, ast.Name) and owner.id in known:
            operands = [*node.args, *(k.value for k in node.keywords if k.arg not in _MODES)]
            found += [f"{rel}:{node.lineno} {owner.id}" for op in operands if _is_prose(op)]
    return found


def raw_path_sites(source: str, rel: str) -> list[tuple[str, str]]:
    """`(file, function)` of each `RawPath(...)` call; a call outside a function names `<module>`."""
    sites: list[tuple[str, str]] = []

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
            )
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "RawPath"
            ):
                sites.append((rel, scope))
            walk(child, inner)

    walk(ast.parse(source), "<module>")
    return sites


def path_slot_scopes(source: str) -> list[str]:
    """The enclosing function of each `path_slot(...)` call."""
    scopes: list[str] = []

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
            )
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "path_slot"
            ):
                scopes.append(scope)
            walk(child, inner)

    walk(ast.parse(source), "<module>")
    return scopes


def _sources() -> list[tuple[str, str]]:
    return [
        (p.relative_to(ROOT).as_posix(), p.read_text(encoding="utf-8"))
        for p in sorted(ROOT.rglob("*.py"))
    ]


def test_no_descriptor_call_passes_prose() -> None:
    found = [f for rel, src in _sources() for f in prose_operands(src, rel)]
    assert found == []


def test_raw_path_is_built_at_the_listed_sites_only() -> None:
    sites = [s for rel, src in _sources() if rel != REGISTRY for s in raw_path_sites(src, rel)]
    assert len(sites) == RAW_PATH_COUNT, sites
    assert {s for s in sites if s not in RAW_PATH_SITES} == set()


def test_the_registry_reaches_path_slot_from_where_only() -> None:
    src = (ROOT / REGISTRY).read_text(encoding="utf-8")
    assert path_slot_scopes(src) == ["_where"]


def test_self_prose_operands_are_found() -> None:
    bad = (
        'X.error(path=f"table {t}")\nX.error(first="a" + b)\nX.message(path="a")\n'
        'X.warning(path="{}".format(t))\n'
    )
    assert len(prose_operands(bad, "m.py", {"X"})) == 4
    ok = "X.error(path=Phrase.URL, base=run_id_folder(name), n=3)\nY.error(path='a')\n"
    assert prose_operands(ok, "m.py", {"X"}) == []


def test_self_raw_path_and_path_slot_scopes_are_found() -> None:
    src = "def a():\n    RawPath(x)\n\ndef b():\n    def c():\n        RawPath(y)\n"
    assert raw_path_sites(src, "m.py") == [("m.py", "a"), ("m.py", "c")]
    assert path_slot_scopes("def _where(v):\n    path_slot(v)\npath_slot(2)\n") == [
        "_where",
        "<module>",
    ]
