"""A `SafeMessageError` builds its typed text when it is shown, never in its constructor.

`SafeMessageError` owns the one `shown` property. Two shapes would put the usage JSON of a
command at risk on an install where the engine cannot load, so this scan of `src/decoy` refuses
both, with no baseline:

- an assignment to an attribute named `shown` (the base class defines it; a subclass or a caller
  that sets it builds its own copy of the fallback);
- an import of `decoy_engine` inside the `__init__` of a `SafeMessageError` subclass.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
BASE = "SafeMessageError"


def _base_names(node: ast.ClassDef) -> set[str]:
    out = set()
    for b in node.bases:
        out.add(b.id if isinstance(b, ast.Name) else getattr(b, "attr", ""))
    return out


def _engine_import(node: ast.AST) -> bool:
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").split(".")[0] == "decoy_engine"
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] == "decoy_engine" for a in node.names)
    return False


def _subclasses(classes: list[tuple[str, ast.ClassDef]]) -> set[str]:
    """`SafeMessageError` and every class derived from it, however deep."""
    names = {BASE}
    while True:
        more = {c.name for _, c in classes if c.name not in names and _base_names(c) & names}
        if not more:
            return names
        names |= more


def _shown_assignments(name: str, tree: ast.AST) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        else:
            continue
        if any(isinstance(t, ast.Attribute) and t.attr == "shown" for t in targets):
            found.append(f"{name}:{node.lineno}: assignment to `.shown`")
    return found


def _init_imports(name: str, cls: ast.ClassDef) -> list[str]:
    inits = [f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == "__init__"]
    return [
        f"{name}:{n.lineno}: engine import in {cls.name}.__init__"
        for init in inits
        for n in ast.walk(init)
        if _engine_import(n)
    ]


def violations(sources: dict[str, str]) -> list[str]:
    """One `name:line: reason` per finding in `sources` (name -> module text)."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    classes = [
        (name, c) for name, t in trees.items() for c in ast.walk(t) if isinstance(c, ast.ClassDef)
    ]
    derived = _subclasses(classes) - {BASE}
    found = [f for name, tree in trees.items() for f in _shown_assignments(name, tree)]
    for name, c in classes:
        if c.name in derived:
            found += _init_imports(name, c)
    return found


def test_no_safe_message_error_assigns_shown_or_loads_the_engine_in_init() -> None:
    sources = {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")
    }
    assert violations(sources) == []


def test_the_scan_sees_both_shapes_in_a_scratch_module() -> None:
    bad = (
        "from decoy._safe_messages import SafeMessageError\n"
        "class A(SafeMessageError):\n"
        "    def __init__(self):\n"
        "        from decoy_engine.safe_output import SafeText\n"
        "        super().__init__(SafeText.const('x'))\n"
        "class B(A):\n"
        "    def __init__(self):\n"
        "        import decoy_engine\n"
        "        self.shown = 'x'\n"
    )
    got = violations({"scratch.py": bad})
    assert len(got) == 3 and sum("engine import" in g for g in got) == 2
    clean = (
        "class C(SafeMessageError):\n"
        "    def __init__(self, t):\n"
        "        super().__init__(lambda: t)\n"
    )
    assert violations({"scratch.py": clean}) == []


# `NameOrFilesRefusal` and `OneFitFileRefusal` are `decoy init`'s own carriers: each builds its
# text lambda inside the class.
_INIT_CARRIERS = {"NameOrFilesRefusal", "OneFitFileRefusal"}
CARRIERS = {"TypedBadParameter", "ParameterRefusal", "NoSuchCommand", *_INIT_CARRIERS}
_BUILDS_ITS_OWN_TEXT = {"NoSuchCommand", *_INIT_CARRIERS}
_PLAIN_USAGE = {"BadParameter", "UsageError", "BadOptionUsage", "MissingParameter"}


def usage_raises(sources: dict[str, str]) -> tuple[dict[str, int], list[str]]:
    """`(raises per "file::function", findings)` for usage errors in `sources`.

    Every carrier construction (a raise, or a factory `return`) must pass a lambda first, so no refusal text is built before the error is shown
    (the engine import lives inside the guarded builder). A plain Click usage class is a finding
    outside `ui/usage_text.py`."""
    found: dict[str, int] = {}
    problems: list[str] = []
    for name, text in sources.items():
        tree = ast.parse(text)
        for func in (f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)):
            for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
                fn = call.func
                cls = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
                if cls in CARRIERS and not name.endswith("ui/usage_text.py"):
                    found[f"{name}::{func.name}"] = found.get(f"{name}::{func.name}", 0) + 1
                    if cls not in _BUILDS_ITS_OWN_TEXT and not (
                        call.args and isinstance(call.args[0], ast.Lambda)
                    ):
                        problems.append(f"{name}:{call.lineno}: {cls} needs a lambda first")
                elif cls in _PLAIN_USAGE and not name.endswith("ui/usage_text.py"):
                    problems.append(f"{name}:{call.lineno}: plain {cls}")
    return found, problems


def test_every_usage_raise_passes_a_lambda() -> None:
    sources = {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")
    }
    assert usage_raises(sources)[1] == []


def test_the_usage_scan_sees_an_eager_text_and_a_plain_class() -> None:
    bad = (
        "def a():\n    raise TypedBadParameter(SafeText.const('x'))\n"
        "def b():\n    raise typer.BadParameter('x')\n"
    )
    factory = "def f():\n    return TypedBadParameter(SafeText.const('x'))\n"
    assert usage_raises({"m.py": factory}) == (
        {"m.py::f": 1},
        ["m.py:2: TypedBadParameter needs a lambda first"],
    )
    ok = "def c():\n    raise TypedBadParameter(lambda: 1)\n"
    assert len(usage_raises({"m.py": bad})[1]) == 2
    assert usage_raises({"m.py": ok}) == ({"m.py::c": 1}, [])
