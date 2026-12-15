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

Fail closed: an argument at a protected parameter counts as typed only when its origin is proven
typed (a ``SafeText`` constructor, a function of ``decoy._safe_messages`` other than the string
bridge, or a project function whose every ``return`` is proven typed). Anything else, such as an
unknown producer, an attribute read, a name bound by tuple unpacking, a loop or ``with`` target,
or a call of a producer that returns plain ``str``, is a call key with form ``unresolved``. The
digest of an unresolved site hashes the expression and the producer returns it traces to, so a
change to a producer body alone changes the key. A ``**`` or ``*`` expansion is keyed on what it
supplies: a literal mapping supplies only its own keys, a producer of mappings supplies the keys
its returns carry, and any other operand is hashed whole.

Imports are resolved by the shared scoped ``bindings()`` and ``qualified()`` of
``tests/sentry/io_policy/_calls.py`` for sink, escape and bridge matching. This module keeps only
the forwarding analysis and the map from a dotted name to a function of the scanned tree.

Ported from the evidence generator ``sink_callers.py`` (F31 AC0/AC1 addendum).
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from tests.sentry.io_policy._calls import Bindings, bindings, leaf, qualified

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
SAFE_MODULE = "decoy._safe_messages."
NOT_TYPED = frozenset({BRIDGE, "render"})
ENGINE_TYPED = frozenset(
    {"decoy_engine.safe_output.render_failure", "decoy_engine.safe_output.safe_error_label"}
)
ENGINE_CLASS = "decoy_engine.safe_output.SafeText"
OPAQUE = "<opaque>"
DEPTH = 4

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


def _opaque(target: ast.AST, out: dict[str, list[ast.expr]]) -> None:
    """Bind every name in ``target`` to an origin the scanner cannot follow."""
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            out.setdefault(node.id, []).append(ast.Name(id=OPAQUE, ctx=ast.Load()))


def _bind(target: ast.expr, value: ast.expr, out: dict[str, list[ast.expr]]) -> None:
    if isinstance(target, ast.Name):
        out.setdefault(target.id, []).append(value)
    elif (
        isinstance(target, ast.Tuple | ast.List)
        and isinstance(value, ast.Tuple | ast.List)
        and len(target.elts) == len(value.elts)
        and not any(isinstance(e, ast.Starred) for e in [*target.elts, *value.elts])
    ):
        for t, v in zip(target.elts, value.elts, strict=True):
            _bind(t, v, out)
    else:
        _opaque(target, out)


def _assignments(scope: ast.AST) -> dict[str, list[ast.expr]]:
    out: dict[str, list[ast.expr]] = {}
    for node in _own(scope):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                _bind(target, node.value, out)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            _bind(node.target, node.value, out)
        elif isinstance(node, ast.NamedExpr):
            _bind(node.target, node.value, out)
        elif isinstance(node, ast.For | ast.AsyncFor):
            _opaque(node.target, out)
        elif isinstance(node, ast.With | ast.AsyncWith):
            for item in node.items:
                if item.optional_vars is not None:
                    _opaque(item.optional_vars, out)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            out.setdefault(node.name, []).append(ast.Name(id=OPAQUE, ctx=ast.Load()))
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


def module_path(module: str, trees: dict[str, ast.Module]) -> str | None:
    """The tree key of a dotted ``decoy.`` module, or None when it is outside the package."""
    parts = [p for p in module.split(".") if p]
    if not parts or parts[0] != "decoy":
        return None
    stem = "/".join(parts[1:])
    for candidate in (f"{stem}.py", f"{stem}/__init__.py" if stem else "__init__.py"):
        if candidate in trees:
            return candidate
    return None


class Index:
    """Maps a name or call to the function it reaches. Imports come from the shared sentry API."""

    def __init__(self, trees: dict[str, ast.Module]):
        self.trees = trees
        self.funcs = [f for path, tree in trees.items() for f in collect(path, tree)]
        self.top = {(f.path, f.qual): f for f in self.funcs if f.owner is None and not f.method}
        self.by_node = {id(f.node): f for f in self.funcs}
        self.consts: dict[str, dict[str, list[ast.expr]]] = {
            path: {k: v for k, v in _assignments(tree).items() if not k.startswith("__")}
            for path, tree in trees.items()
        }
        self._module_bound = {path: bindings(tree) for path, tree in trees.items()}
        self._bound: dict[int, Bindings] = {}

    def bound(self, path: str, scope: Func | None) -> Bindings:
        """The imports visible in ``scope``: its module, then each enclosing function inward."""
        if scope is None:
            return self._module_bound[path]
        if id(scope) not in self._bound:
            merged = dict(self.bound(path, scope.owner))
            merged.update(bindings(scope.node))
            self._bound[id(scope)] = merged
        return self._bound[id(scope)]

    def dotted(self, name: str, depth: int = 0) -> Func | None:
        """The function a dotted ``decoy.`` name reaches, following re-exports."""
        parts = name.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            module = module_path(".".join(parts[:cut]), self.trees)
            if module is None:
                continue
            rest = parts[cut:]
            if len(rest) != 1:
                return None
            if (module, rest[0]) in self.top:
                return self.top[(module, rest[0])]
            again = self._module_bound[module].get(rest[0])
            return self.dotted(again, depth + 1) if again and depth < 3 else None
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
        dotted = self.bound(path, caller).get(name)
        return self.dotted(dotted) if dotted else None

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
            name = qualified(func, self.bound(path, caller))
            if name is not None:
                found = self.dotted(name)
                if found is not None:
                    return found
                if module_path(name.rpartition(".")[0], self.trees) is not None:
                    return None
            return self.method_func(func.attr, path)
        return None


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


Form = tuple[str, str]


def _join(parts: list[Form]) -> Form | None:
    if not parts:
        return None
    return "|".join(sorted({p[0] for p in parts})), "|".join(p[1] for p in parts)


class Origin:
    """Proves an argument typed, or names its plain form, with a value-free digest input.

    ``form`` returns None only for an origin proven typed (or a forwarded protected parameter,
    whose ``decl`` key and callers carry it). Anything else is a ``Form``.
    """

    def __init__(self, walk: Walk, path: str, caller: Func | None, depth: int = 0):
        self.walk, self.path, self.caller, self.depth = walk, path, caller, depth

    def _sub(self, target: Func) -> Origin:
        return Origin(self.walk, target.path, target, self.depth + 1)

    def _returns(self, target: Func) -> list[ast.expr]:
        return [
            n.value for n in _own(target.node) if isinstance(n, ast.Return) and n.value is not None
        ]

    def trace(self, node: ast.expr) -> str:
        """The normalized expression plus what a name or producer call resolves to, one level."""
        parts = [ast.dump(node)]
        if self.depth < DEPTH:
            if isinstance(node, ast.Name):
                parts += [ast.dump(v) for v in self._scope_values(node.id)]
            elif isinstance(node, ast.Call):
                target = self.walk.index.resolve(node.func, self.caller, self.path)
                if target is not None and not target.is_class:
                    sub = self._sub(target)
                    parts += [sub.trace(r) for r in self._returns(target)]
        return "|".join(parts)

    def _scope_values(self, name: str) -> list[ast.expr]:
        scope = self.caller
        while scope is not None:
            if name in scope.assigns():
                return scope.assigns()[name]
            scope = scope.owner
        return self.walk.index.consts[self.path].get(name, [])

    def _name(self, node: ast.Name, seen: frozenset[str]) -> Form | None:
        if node.id == OPAQUE:
            return "unresolved", "opaque"
        if node.id in seen:
            return None
        scope = self.caller
        while scope is not None:
            is_param = node.id in {*scope.params, *scope.keyword_only}
            if is_param or node.id in scope.assigns():
                parts = [
                    p
                    for v in scope.assigns().get(node.id, [])
                    if (p := self.form(v, seen | {node.id}))
                ]
                if is_param and node.id not in scope.protected:
                    parts.append(("unresolved", f"param:{node.id}"))
                return _join(parts)
            scope = scope.owner
        values = self.walk.index.consts[self.path].get(node.id)
        if not values:
            return "unresolved", self.trace(node)
        return _join([p for v in values if (p := self.form(v, seen | {node.id}))])

    def _call(self, node: ast.Call, seen: frozenset[str]) -> Form | None:
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id == "str" and node.args:
            return "str", ast.dump(node)
        if isinstance(fn, ast.Attribute) and fn.attr in {"format", "join"}:
            if self.form(fn.value, seen):
                return fn.attr, ast.dump(node)
        dotted = qualified(fn, self.walk.index.bound(self.path, self.caller))
        if dotted is not None and _typed_name(dotted):
            return None
        target = self.walk.index.resolve(fn, self.caller, self.path)
        unresolved: Form = "unresolved", self.trace(node)
        if target is None or target.is_class or target.protected or self.depth >= DEPTH:
            return unresolved
        returns = self._returns(target)
        if not returns:
            return unresolved
        sub = self._sub(target)
        return unresolved if any(sub.form(r) for r in returns) else None

    def form(self, node: ast.expr, seen: frozenset[str] = frozenset()) -> Form | None:
        """``(form, digest input)`` of an expression not proven typed, else None."""
        dump = ast.dump(node)
        if isinstance(node, ast.Constant):
            return ("literal", dump) if _is_plain_str_const(node) else None
        if isinstance(node, ast.JoinedStr):
            return "fstring", dump
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mod) and self.form(node.left, seen):
                return "percent", dump
            if isinstance(node.op, ast.Add) and (
                self.form(node.left, seen) or self.form(node.right, seen)
            ):
                return "concat", dump
            return "unresolved", self.trace(node)
        if isinstance(node, ast.IfExp):
            parts = [p for p in (self.form(node.body, seen), self.form(node.orelse, seen)) if p]
            if not parts:
                return None
            definite = [p for p in parts if p[0] != "unresolved"]
            return ("ifexp", "|".join(p[1] for p in parts)) if definite else _join(parts)
        if isinstance(node, ast.Name):
            return self._name(node, seen)
        if isinstance(node, ast.Call):
            return self._call(node, seen)
        return "unresolved", self.trace(node)

    def mappings(self, node: ast.expr) -> list[tuple[ast.Dict, Origin]] | None:
        """The dict literals an expression may be, each with the origin that reads its values."""
        if isinstance(node, ast.Dict):
            if any(k is None or not _is_plain_str_const(k) for k in node.keys):
                return None
            return [(node, self)]
        if self.depth >= DEPTH:
            return None
        if isinstance(node, ast.Name):
            values = self._scope_values(node.id)
            found = [self.mappings(v) for v in values]
            if not values or any(m is None for m in found):
                return None
            return [pair for m in found if m for pair in m]
        if isinstance(node, ast.Call):
            target = self.walk.index.resolve(node.func, self.caller, self.path)
            if target is None or target.is_class:
                return None
            sub = self._sub(target)
            returns = self._returns(target)
            found = [sub.mappings(r) for r in returns]
            if not returns or any(m is None for m in found):
                return None
            return [pair for m in found if m for pair in m]
        return None


def _typed_name(dotted: str) -> bool:
    """A callee that returns ``SafeText``: a ``SafeText`` constructor or a checked producer."""
    if dotted in ENGINE_TYPED or dotted == ENGINE_CLASS or dotted.startswith(f"{ENGINE_CLASS}."):
        return True
    return dotted.startswith(SAFE_MODULE) and dotted[len(SAFE_MODULE) :] not in NOT_TYPED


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


def _supplied(call: ast.Call, target: Func, param: str, origin: Origin) -> list[Form]:
    """The untyped ways ``call`` supplies ``param``: a plain argument or what an expansion carries."""
    plain = dict(bound(call, target))
    if param in plain:
        found = origin.form(plain[param])
        return [found] if found else []
    params = (
        target.params[1:]
        if target.method and isinstance(call.func, ast.Attribute)
        else target.params
    )
    out: list[Form] = []
    for item in call.keywords:
        if item.arg is not None:
            continue
        pairs = origin.mappings(item.value)
        if pairs is None:
            out.append(("unresolved", origin.trace(item.value)))
            continue
        for mapping, reader in pairs:
            for key, value in zip(mapping.keys, mapping.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == param:
                    if found := reader.form(value):
                        out.append(found)
    star = next((i for i, a in enumerate(call.args) if isinstance(a, ast.Starred)), None)
    if star is not None and param in params and params.index(param) >= star:
        operand = call.args[star].value  # type: ignore[attr-defined]
        slot = params.index(param) - star
        if isinstance(operand, ast.Tuple | ast.List) and not any(
            isinstance(e, ast.Starred) for e in operand.elts
        ):
            if slot < len(operand.elts) and (found := origin.form(operand.elts[slot])):
                out.append(found)
        else:
            out.append(("unresolved", origin.trace(operand)))
    return out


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
        if "call" not in families:
            break
        origin = Origin(walk, path, caller)
        where = _func_of(walk, caller)
        for param in sorted(target.protected):
            for form, text in _supplied(node, target, param, origin):
                if not set(form.split("|")) & (forms | {"unresolved"}):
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
                if (
                    leaf(node, index.bound(path, caller)) == BRIDGE
                    and "bridge" in families
                    and not _defines(caller, path)
                ):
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
