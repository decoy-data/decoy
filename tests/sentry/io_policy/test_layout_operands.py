"""G-ONE-LAYOUT-OPERAND: a layout refusal names a place only through a typed operand.

A descriptor slot takes a `Phrase`, a `Loc`, a path, a count or typed text. A plain `str` is a
sink miss, so the class "CLI prose or a user key reaches the path rule" cannot come back. Three
checks hold that in place:

- no call of a registry descriptor (`X.error`, `X.message`, `X.warning`) or of a composer
  (`run_id_folder`, `claim_file`, `table_name`, `flag_nul`) has an operand that is, or holds
  anywhere inside it, a string literal, an f-string, a `%` or `+` join, a `.format` call or a
  `str()`, `repr()` or `format()` call;
- `RawPath` is built at exactly the listed sites (file, function, operand), each a path the user
  typed, never a table key or a config name. Qualified calls (`io.RawPath(...)`) and import
  aliases (`import RawPath as R`) are resolved, so they count too;
- the registry reaches `path_slot` from one place only, the `os.PathLike` branch of `_where`.

Named limit: a plain `str` held in a variable is stopped by the type check and the run-time sink
miss, not by this sentry.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import decoy.cli.io._layout_errors as registry

ROOT = Path(__file__).resolve().parents[3] / "src" / "decoy"
REGISTRY = "cli/io/_layout_errors.py"
_VERBS = {"error", "message", "warning"}
COMPOSERS = {"run_id_folder", "claim_file", "table_name", "flag_nul"}
_TEXTUAL = {"str", "repr", "format"}
# A keyword that picks a fixed sentence (`rule="key"`), not text that is shown.
_MODES = {"rule"}
# Each approved `RawPath(...)`: (file, enclosing function, the operand's source).
RAW_PATH_SITES = {
    ("cli/io/_layout.py", "pipeline_name_for", "yaml_rel"),
    ("cli/io/_layout.py", "pipeline_name_for", "other"),
    ("cli/io/_layout.py", "open", "other"),
    ("cli/io/_layout.py", "place_target", "raw"),
    ("cli/io/_pipelines.py", "_by_path", "token.raw"),
    ("cli/io/_pipelines.py", "_operand", "text"),
    ("cli/io/_placement.py", "layout_issues", "raw"),
}
DESCRIPTORS = {n for n, v in vars(registry).items() if isinstance(v, registry.Descriptor)}


def _final_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _prose_in(node: ast.expr) -> bool:
    """Whether the operand is or holds prose: a literal, an f-string, a join, a format or a
    `str()` call. A string inside a subscript or an attribute chain's call (`Loc.of("a", x)`)
    is a key or a name part, so only the top level and every sub-expression that builds text
    count."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    for sub in ast.walk(node):
        if isinstance(sub, ast.JoinedStr):
            return True
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Add, ast.Mod)):
            if any(
                isinstance(x, (ast.Constant, ast.JoinedStr)) or _prose_in(x)
                for x in (sub.left, sub.right)
            ):
                return True
        if isinstance(sub, ast.Call):
            name = _final_name(sub.func)
            if name in _TEXTUAL and isinstance(sub.func, ast.Name):
                return True
            if isinstance(sub.func, ast.Attribute) and sub.func.attr == "format":
                return True
    return False


def prose_operands(source: str, rel: str, names: set[str] | None = None) -> list[str]:
    """`file:line` of each descriptor or composer call that passes prose as an operand."""
    known = DESCRIPTORS if names is None else names
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        which: str | None = None
        if isinstance(func, ast.Attribute) and func.attr in _VERBS:
            owner = _final_name(func.value)
            if owner in known:
                which = owner
        elif _final_name(func) in COMPOSERS:
            which = _final_name(func)
        if which is None:
            continue
        operands = [*node.args, *(k.value for k in node.keywords if k.arg not in _MODES)]
        found += [f"{rel}:{node.lineno} {which}" for op in operands if _prose_in(op)]
    return found


def _aliases(tree: ast.AST, target: str) -> set[str]:
    """The local names that mean `target` (imported under another name too)."""
    names = {target}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {a.asname for a in node.names if a.name == target and a.asname}
    return names


def raw_path_sites(source: str, rel: str) -> list[tuple[str, str, str]]:
    """`(file, function, operand)` of each call that builds a `RawPath`, by plain name, import
    alias or qualified name (`io.RawPath(...)`). A call outside a function names `<module>`."""
    tree = ast.parse(source)
    local = _aliases(tree, "RawPath")
    sites: list[tuple[str, str, str]] = []

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
            )
            if isinstance(child, ast.Call):
                func = child.func
                hit = (isinstance(func, ast.Name) and func.id in local) or (
                    isinstance(func, ast.Attribute) and func.attr == "RawPath"
                )
                if hit:
                    arg = ast.unparse(child.args[0]) if child.args else "<none>"
                    sites.append((rel, scope, arg))
            walk(child, inner)

    walk(tree, "<module>")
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


def test_no_descriptor_or_composer_call_passes_prose() -> None:
    found = [f for rel, src in _sources() for f in prose_operands(src, rel)]
    assert found == []


def test_raw_path_is_built_at_the_pinned_sites_only() -> None:
    sites = [s for rel, src in _sources() if rel != REGISTRY for s in raw_path_sites(src, rel)]
    assert sorted(sites) == sorted(RAW_PATH_SITES)


def test_the_registry_reaches_path_slot_from_where_only() -> None:
    src = (ROOT / REGISTRY).read_text(encoding="utf-8")
    assert path_slot_scopes(src) == ["_where"]


@pytest.mark.parametrize(
    "bad",
    [
        'X.error(path=f"table {t}")',
        'X.error(first="a" + b)',
        'X.message(path="a")',
        'X.warning(path="{}".format(t))',
        "X.error(path=str(value))",
        'X.error(path=run_id_folder(f"{path}"))',
        "X.error(path=Loc.of(str(a), b))",
        "reg.X.error(path=repr(v))",
        "run_id_folder(str(name))",
        'claim_file(name + "x")',
        'table_name(f"{t}")',
        'flag_nul("--result")',
    ],
)
def test_self_seeded_prose_operands_are_found(bad: str) -> None:
    assert len(prose_operands(bad + "\n", "m.py", {"X"})) >= 1


def test_self_clean_operands_pass() -> None:
    ok = (
        "X.error(path=Phrase.URL, base=run_id_folder(name), n=3, f=Loc.of('a', t, 'b'))\n"
        "Y.error(path='a')\nclaim_file(declared)\ntable_name(table)\nX.error(rule='key')\n"
    )
    assert prose_operands(ok, "m.py", {"X"}) == []


@pytest.mark.parametrize(
    "src",
    [
        "def f():\n    RawPath(x)\n",
        "def f():\n    io.RawPath(x)\n",
        "from decoy.cli.io import RawPath as R\ndef f():\n    R(x)\n",
        "def f():\n    a.b.RawPath(x)\n",
    ],
)
def test_self_raw_path_calls_are_resolved(src: str) -> None:
    assert raw_path_sites(src, "m.py") == [("m.py", "f", "x")]


def test_self_scopes_and_path_slot() -> None:
    src = "def a():\n    RawPath(x)\n\ndef b():\n    def c():\n        RawPath(y)\n"
    assert raw_path_sites(src, "m.py") == [("m.py", "a", "x"), ("m.py", "c", "y")]
    assert path_slot_scopes("def _where(v):\n    path_slot(v)\npath_slot(2)\n") == [
        "_where",
        "<module>",
    ]
