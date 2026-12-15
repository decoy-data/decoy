"""The sink text rules: where plain ``str`` reaches a CLI error sink (F31 AC1h S0).

A sink is a function or constructor whose parameter is displayed to the user as error text
(``SINKS``). A helper that forwards one of its own parameters into a sink, or into another helper,
protects that parameter too (fixed point, renamed parameters followed). Three site families are
counted, each by a stable key with its multiplicity:

- ``decl``: ``file::function::param``. A protected parameter whose annotation includes ``str`` or
  is missing, ``Any`` or ``object``.
- ``call``: ``file::function::param::form::digest``. A call whose argument at a protected
  parameter is a definite plain form (``literal``, ``fstring``, ``concat``, ``percent``, ``str``,
  ``format``, ``join``, ``ifexp``), whatever the parameter's annotation says: CI runs no mypy, so a
  literal at a ``SafeText``-only helper is just as untyped at run time. A ``*args`` or ``**kwargs``
  expansion that may carry the parameter, and a default that supplies displayed text, are
  ``unresolved`` and ``default``.
- ``escape``: ``file::function::name::escape::digest``. A reference to a sink or helper that is
  not a direct call (``functools.partial``, an assignment, a dict of callables, ``getattr`` by
  string). The resolver cannot follow those.
- ``bridge``: ``file::function::checked_or_legacy_str::bridge``. A use of the legacy string bridge.

The digest hashes the caller-side expression (normalized, no line numbers or formatting) with the
resolved callee and parameter, so replacing one call with another in the same function and form
changes the key. Keys never hold source text.

Not resolved in S0 (listed in the baseline reason, closed by S1 to S7): a name bound by tuple
unpacking from a producer, an attribute such as ``problem.message``, and a call of a producer that
returns plain ``str``. They are not definite forms here.

Ported from the evidence generator ``sink_callers.py`` (F31 AC0/AC1 addendum).
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "src" / "decoy"

_PRE = "preflight/_result.py"
SINKS: dict[tuple[str, str], frozenset[str]] = {
    ("ui/output.py", "emit_error"): frozenset({"message", "hint"}),
    ("ui/output.py", "emit_crash_document"): frozenset({"message"}),
    ("ui/output.py", "emit_crash_text"): frozenset({"message", "hint", "traceback_note"}),
    ("cli/run/_result.py", "report_error"): frozenset({"text", "hint"}),
    ("cli/run/_result.py", "finish_error"): frozenset({"text"}),
    ("cli/run/_result.py", "HumanLine"): frozenset({"text"}),
    ("cli/ci.py", "_refuse"): frozenset({"message"}),
    ("distribution/first_install.py", "_refuse"): frozenset({"reason"}),
    ("cli/gate/_layers.py", "GateFinding"): frozenset({"message", "hint"}),
    (f"cli/{_PRE}", "_CheckResult"): frozenset({"message"}),
    (f"cli/{_PRE}", "_PreflightAccumulator.add_pass"): frozenset({"message"}),
    (f"cli/{_PRE}", "_PreflightAccumulator.add_warn"): frozenset({"message"}),
    (f"cli/{_PRE}", "_PreflightAccumulator.add_fail"): frozenset({"message"}),
}
BRIDGE = "checked_or_legacy_str"
PLAIN_ANNOTATIONS = frozenset({"str", "Any", "object"})
FAMILIES = frozenset({"decl", "call", "escape", "bridge"})
FORMS = frozenset({"literal", "fstring", "concat", "percent", "str", "format", "join", "ifexp"})

WHY = (
    "plain text at an error sink recorded when the sink text ratchet landed (F31 AC1h S0, "
    "approved by the owner on 2026-12-15); type the text at its source and delete this entry, "
    "never raise it"
)


class Site(NamedTuple):
    family: str
    key: str


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:12]


class Func:
    """A function, method or sink class, with the parameters that reach a sink."""

    def __init__(self, path: str, node: ast.AST, qual: str, owner: Func | None, method: bool):
        self.path, self.node, self.qual, self.owner, self.method = path, node, qual, owner, method
        self.name = node.name  # type: ignore[attr-defined]
        self.is_class = isinstance(node, ast.ClassDef)
        self.annotations: dict[str, ast.expr | None] = {}
        self.defaults: dict[str, ast.expr] = {}
        self.params: list[str] = []
        self.keyword_only: list[str] = []
        self.has_var = False
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    self.params.append(item.target.id)
                    self.annotations[item.target.id] = item.annotation
                    if item.value is not None:
                        self.defaults[item.target.id] = item.value
        else:
            args = node.args  # type: ignore[attr-defined]
            positional = [*args.posonlyargs, *args.args]
            self.params = [a.arg for a in positional]
            self.keyword_only = [a.arg for a in args.kwonlyargs]
            self.has_var = args.vararg is not None or args.kwarg is not None
            for a in [*positional, *args.kwonlyargs]:
                self.annotations[a.arg] = a.annotation
            for a, d in zip(reversed(positional), reversed(args.defaults), strict=False):
                self.defaults[a.arg] = d
            for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True):
                if d is not None:
                    self.defaults[a.arg] = d
        self.protected: set[str] = set(SINKS.get((path, qual), ()))
        self._assigns: dict[str, list[ast.expr]] | None = None

    def assigns(self) -> dict[str, list[ast.expr]]:
        if self._assigns is None:
            self._assigns = _assignments(self.node)
        return self._assigns


def _own(scope: ast.AST) -> Iterator[ast.AST]:
    """Nodes of ``scope`` outside any function or class nested in it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _bind(target: ast.expr, value: ast.expr, out: dict[str, list[ast.expr]]) -> None:
    if isinstance(target, ast.Name):
        out.setdefault(target.id, []).append(value)
    elif isinstance(target, ast.Tuple | ast.List) and isinstance(value, ast.Tuple | ast.List):
        if len(target.elts) == len(value.elts):
            for t, v in zip(target.elts, value.elts, strict=True):
                _bind(t, v, out)


def _assignments(scope: ast.AST) -> dict[str, list[ast.expr]]:
    out: dict[str, list[ast.expr]] = {}
    for node in _own(scope):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                _bind(target, node.value, out)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            _bind(node.target, node.value, out)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            if isinstance(node.op, ast.Add):
                wrapped = ast.BinOp(left=ast.Constant(""), op=ast.Add(), right=node.value)
                out.setdefault(node.target.id, []).append(wrapped)
    return out


def collect(path: str, tree: ast.Module) -> list[Func]:
    found: list[Func] = []

    def walk(node: ast.AST, owner: Func | None, prefix: str, in_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                f = Func(path, child, prefix + child.name, owner, in_class)
                found.append(f)
                walk(child, f, f"{f.qual}.", False)
            elif isinstance(child, ast.ClassDef):
                qual = prefix + child.name
                if (path, qual) in SINKS:
                    found.append(Func(path, child, qual, owner, False))
                walk(child, owner, f"{qual}.", True)
            else:
                walk(child, owner, prefix, in_class)

    walk(tree, None, "", False)
    return found


def module_path(
    module: str | None, level: int, here: str, trees: dict[str, ast.Module]
) -> str | None:
    """The tree key of an imported module, or None when it is outside the package."""
    parts = [p for p in (module or "").split(".") if p]
    if level:
        base = list(Path(here).parent.parts)
        parts = [*base[: len(base) - (level - 1)], *parts]
    elif parts and parts[0] == "decoy":
        parts = parts[1:]
    else:
        return None
    stem = "/".join(parts)
    for candidate in (f"{stem}.py", f"{stem}/__init__.py" if stem else "__init__.py"):
        if candidate in trees:
            return candidate
    return None


class Index:
    """Resolves a name or call to the function it reaches, by scope and by import."""

    def __init__(self, trees: dict[str, ast.Module]):
        self.trees = trees
        self.funcs = [f for path, tree in trees.items() for f in collect(path, tree)]
        self.top = {(f.path, f.qual): f for f in self.funcs if f.owner is None and not f.method}
        self.by_node = {id(f.node): f for f in self.funcs}
        self.names: dict[str, dict[str, tuple[str, str]]] = {}
        self.modules: dict[str, dict[str, str]] = {}
        self.consts: dict[str, dict[str, list[ast.expr]]] = {}
        for path, tree in trees.items():
            names, modules = self.names.setdefault(path, {}), self.modules.setdefault(path, {})
            self.consts[path] = {
                k: v for k, v in _assignments_module(tree).items() if not k.startswith("__")
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    source = module_path(node.module, node.level, path, trees)
                    for alias in node.names:
                        shown = alias.asname or alias.name
                        dotted = f"{node.module}.{alias.name}" if node.module else alias.name
                        child = module_path(dotted, node.level, path, trees)
                        if child is not None:
                            modules[shown] = child
                        elif source is not None:
                            names[shown] = (source, alias.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        target = module_path(alias.name, 0, path, trees)
                        if target is not None and alias.asname:
                            modules[alias.asname] = target

    def exported(self, module: str, name: str, depth: int = 0) -> Func | None:
        if (module, name) in self.top:
            return self.top[(module, name)]
        if depth < 3 and name in self.names.get(module, {}):
            return self.exported(*self.names[module][name], depth + 1)
        return None

    def name_func(self, name: str, caller: Func | None, path: str) -> Func | None:
        scope = caller
        while scope is not None:
            for f in self.funcs:
                if f.owner is scope and f.name == name and not f.method:
                    return f
            scope = scope.owner
        if (path, name) in self.top:
            return self.top[(path, name)]
        if name in self.names.get(path, {}):
            return self.exported(*self.names[path][name])
        return None

    def method_func(self, attr: str, path: str) -> Func | None:
        marked = [f for f in self.funcs if f.method and f.name == attr and f.protected]
        if len(marked) == 1:
            return marked[0]
        folder = str(Path(path).parent)
        same = [
            f
            for f in self.funcs
            if f.method and f.name == attr and str(Path(f.path).parent) == folder
        ]
        return same[0] if len(same) == 1 else None

    def resolve(self, func: ast.expr, caller: Func | None, path: str) -> Func | None:
        if isinstance(func, ast.Name):
            return self.name_func(func.id, caller, path)
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) and func.value.id in self.modules[path]:
                return self.exported(self.modules[path][func.value.id], func.attr)
            return self.method_func(func.attr, path)
        return None


def _assignments_module(tree: ast.Module) -> dict[str, list[ast.expr]]:
    return _assignments(tree)


def bound(call: ast.Call, target: Func) -> Iterator[tuple[str, ast.expr]]:
    """Yield (parameter name, argument node) for each plainly bound argument of ``call``."""
    by_attribute = isinstance(call.func, ast.Attribute)
    params = target.params[1:] if target.method and by_attribute else target.params
    for position, value in enumerate(call.args):
        if isinstance(value, ast.Starred):
            break
        if position < len(params):
            yield params[position], value
    for item in call.keywords:
        if item.arg is not None:
            yield item.arg, item.value


def _expands(call: ast.Call, target: Func, param: str) -> bool:
    """True when a ``*args`` or ``**kwargs`` expansion of ``call`` may carry ``param``."""
    by_attribute = isinstance(call.func, ast.Attribute)
    params = target.params[1:] if target.method and by_attribute else target.params
    if any(k.arg == param for k in call.keywords):
        return False
    if any(k.arg is None for k in call.keywords):
        return True
    star = next((i for i, a in enumerate(call.args) if isinstance(a, ast.Starred)), None)
    if star is None:
        return False
    return param not in params or params.index(param) >= star


class Walk:
    """The marked index and the traversal state shared by the site rules."""

    def __init__(self, trees: dict[str, ast.Module]):
        self.trees = trees
        self.index = Index(trees)
        self._mark()

    def _mark(self) -> None:
        index = self.index
        changed = True
        while changed:
            changed = False
            for f in index.funcs:
                if f.is_class:
                    continue
                own = {*f.params, *f.keyword_only}
                for node in _own(f.node):
                    if not isinstance(node, ast.Call):
                        continue
                    target = index.resolve(node.func, f, f.path)
                    if target is None or not target.protected or target is f:
                        continue
                    for param, value in bound(node, target):
                        if param not in target.protected:
                            continue
                        if isinstance(value, ast.Name) and value.id in own - {"self", "cls"}:
                            if value.id not in f.protected:
                                f.protected.add(value.id)
                                changed = True

    def calls(self) -> Iterator[tuple[str, ast.Call, Func | None, Func]]:
        for path, tree in self.trees.items():
            stack: list[tuple[ast.AST, Func | None]] = [(tree, None)]
            while stack:
                node, caller = stack.pop()
                if isinstance(node, ast.Call):
                    target = self.index.resolve(node.func, caller, path)
                    if target is not None and target.protected and target is not caller:
                        yield path, node, caller, target
                inner = self.index.by_node.get(id(node), caller)
                stack.extend((child, inner) for child in ast.iter_child_nodes(node))


def _is_plain_str_const(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


class Origin:
    """Resolves an argument expression to a definite plain form, with a value-free digest."""

    def __init__(self, walk: Walk, path: str, caller: Func | None):
        self.walk, self.path, self.caller = walk, path, caller

    def _values(self, name: str) -> list[ast.expr] | None:
        scope = self.caller
        while scope is not None:
            if name in scope.assigns():
                return scope.assigns()[name]
            if name in {*scope.params, *scope.keyword_only}:
                return None
            scope = scope.owner
        return self.walk.index.consts[self.path].get(name)

    def form(self, node: ast.expr, seen: frozenset[str] = frozenset()) -> tuple[str, str] | None:
        """``(form, origin digest input)`` of a definite plain expression, else None."""
        dump = ast.dump(node)
        if _is_plain_str_const(node):
            return "literal", dump
        if isinstance(node, ast.JoinedStr):
            return "fstring", dump
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mod) and self.form(node.left, seen):
                return "percent", dump
            if isinstance(node.op, ast.Add) and (
                self.form(node.left, seen) or self.form(node.right, seen)
            ):
                return "concat", dump
            return None
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id == "str" and node.args:
                return "str", dump
            if isinstance(fn, ast.Attribute) and fn.attr in {"format", "join"}:
                if self.form(fn.value, seen):
                    return fn.attr, dump
            return None
        if isinstance(node, ast.IfExp):
            parts = [p for p in (self.form(node.body, seen), self.form(node.orelse, seen)) if p]
            return ("ifexp", "|".join(p[1] for p in parts)) if parts else None
        if isinstance(node, ast.Name):
            if node.id in seen or (self.caller and node.id in self.caller.protected):
                return None
            values = self._values(node.id)
            if not values:
                return None
            parts = [p for p in (self.form(v, seen | {node.id}) for v in values) if p]
            if not parts:
                return None
            forms = "|".join(sorted({p[0] for p in parts}))
            return forms, "|".join(p[1] for p in parts)
        return None


def _flagged(annotation: ast.expr | None, aliases: dict[str, list[ast.expr]]) -> bool:
    if annotation is None:
        return True
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return True
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name):
            if node.id in PLAIN_ANNOTATIONS:
                return True
            for value in aliases.get(node.id, []):
                if _flagged(value, {}):
                    return True
        elif isinstance(node, ast.Attribute) and node.attr in PLAIN_ANNOTATIONS:
            return True
    return False


def _func_of(walk: Walk, stack_owner: Func | None) -> str:
    return stack_owner.qual if stack_owner is not None else "<module>"


def scan_trees(
    trees: dict[str, ast.Module], families: frozenset[str] = FAMILIES, forms: frozenset[str] = FORMS
) -> list[Site]:
    walk = Walk(trees)
    sites: list[Site] = []
    if "decl" in families:
        for f in walk.index.funcs:
            aliases = walk.index.consts[f.path]
            for param in sorted(f.protected):
                if _flagged(f.annotations.get(param), aliases):
                    sites.append(Site("decl", f"{f.path}::{f.qual}::{param}"))
    for path, node, caller, target in walk.calls():
        if not ({"call"} & families):
            break
        origin = Origin(walk, path, caller)
        where = _func_of(walk, caller)
        for param in sorted(target.protected):
            bound_args = dict(bound(node, target))
            if param in bound_args:
                found = origin.form(bound_args[param])
                if found is None:
                    continue
                form, text = found
                if (
                    not set(form.split("|")) <= forms | {"unresolved"}
                    and not set(form.split("|")) & forms
                ):
                    continue
                if not set(form.split("|")) & forms:
                    continue
            elif _expands(node, target, param):
                form, text = "unresolved", "expansion"
            else:
                continue
            digest = _digest(target.path, target.qual, param, text)
            sites.append(Site("call", f"{path}::{where}::{param}::{form}::{digest}"))
    if "call" in families:
        for f in walk.index.funcs:
            for param in sorted(f.protected):
                default = f.defaults.get(param)
                if default is not None and _is_plain_str_const(default):
                    sites.append(
                        Site(
                            "call",
                            f"{f.path}::{f.qual}::{param}::default::{_digest(ast.dump(default))}",
                        )
                    )
    sites.extend(_escapes_and_bridge(walk, families))
    return sites


def _type_positions(tree: ast.Module) -> set[int]:
    """Ids of nodes that only name a type: annotations, base classes and ``isinstance`` classes."""
    marked: set[int] = set()

    def mark(node: ast.AST | None) -> None:
        if node is not None:
            marked.update(id(n) for n in ast.walk(node))

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            mark(node.returns)
            args = node.args
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                mark(a.annotation if a is not None else None)
        elif isinstance(node, ast.AnnAssign):
            mark(node.annotation)
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                mark(base)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"isinstance", "issubclass"} and len(node.args) >= 2:
                mark(node.args[1])
    return marked


def _escapes_and_bridge(walk: Walk, families: frozenset[str]) -> Iterator[Site]:
    index = walk.index
    for path, tree in walk.trees.items():
        typed = _type_positions(tree)
        stack: list[tuple[ast.AST, ast.AST | None, Func | None]] = [(tree, None, None)]
        while stack:
            node, parent, caller = stack.pop()
            callee = isinstance(parent, ast.Call) and parent.func is node
            where = _func_of(walk, caller)
            if (
                isinstance(node, ast.Name | ast.Attribute)
                and isinstance(getattr(node, "ctx", None), ast.Load)
                and id(node) not in typed
            ):
                ident = node.id if isinstance(node, ast.Name) else node.attr
                if ident == BRIDGE and "bridge" in families and not _defines(caller, path):
                    yield Site("bridge", f"{path}::{where}::{BRIDGE}::bridge")
                elif not callee and "escape" in families:
                    target = index.resolve(node, caller, path)
                    if target is not None and target.protected and target is not caller:
                        kind = type(parent).__name__
                        yield Site(
                            "escape",
                            f"{path}::{where}::{ident}::escape::{_digest(target.path, target.qual, kind)}",
                        )
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and _is_plain_str_const(node.args[1])
                and "escape" in families
            ):
                named = str(node.args[1].value)  # type: ignore[attr-defined]
                if any(f.name == named and f.protected for f in index.funcs):
                    yield Site(
                        "escape", f"{path}::{where}::{named}::escape::{_digest('getattr', named)}"
                    )
            inner = index.by_node.get(id(node), caller)
            stack.extend((child, node, inner) for child in ast.iter_child_nodes(node))


def _defines(caller: Func | None, path: str) -> bool:
    return caller is not None and caller.name == BRIDGE


def load(root: Path) -> dict[str, ast.Module]:
    return {
        p.relative_to(root).as_posix(): ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(root.rglob("*.py"))
        if "__pycache__" not in p.parts
    }


def scan_tree(root: Path = SRC) -> list[Site]:
    return scan_trees(load(root))


def census(sites: list[Site]) -> dict[str, int]:
    """Site key to how many sites share it. This is what the baseline records, as ``max``."""
    counts: dict[str, int] = {}
    for site in sites:
        counts[site.key] = counts.get(site.key, 0) + 1
    return dict(sorted(counts.items()))


def reasons() -> dict[str, str]:
    """Baseline source for the registry test: the keys of the live census."""
    return {key: WHY for key in census(scan_tree())}
