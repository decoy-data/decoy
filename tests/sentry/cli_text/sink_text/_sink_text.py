"""The legacy text rules: every place that still builds plain error text (F31 AC1h S0).

Old plain text carries a marker. ``decoy._safe_messages.legacy_text(value)`` is the only way to
build one, so a mint site is a place that has not typed its text yet. This scanner counts the mint
sites; it does not trace values. The runtime switch ``DECOY_TEST_STRICT_PLAIN_TEXT`` (tests only)
finds a producer that skipped its mint, and table B (``TABLE_B``) pins where each sink checks.

KEY ``path::qualname::digest12`` with value ``{max, reason}``. ``path`` is repo-relative POSIX.
``qualname`` is the outermost def that holds the mint (``f``, ``Class.method``; a nested def
counts toward its outer def). A mint outside any def must be the value of a single-name
``Assign`` or ``AnnAssign`` at module or class level: ``<NAME>`` or ``Class.<NAME>``. The digest
hashes the whole region by ``canon``: stable across Python 3.10 to 3.13, no line or column, no
docstring, no ``None`` or empty field. Editing a pinned region changes its key, which the ratchet
reads as a new key.

HARD FAILURES (the scan raises ``HardFailure``, naming the file, scope and shape, never source):
an aliased or star import of the marker module; ``legacy_text`` used other than as a direct call
with one positional argument (alias, assignment, ``partial``, a string name); that argument a
bare parameter of its function; ``LegacyText`` used outside an annotation; a mint in any other
placement. In ``decoy._safe_messages`` only the implementation forms are accepted (the keyed
constructor in ``legacy_text``, the exact-type comparisons, and the reduction in ``_Marked``);
the same form in a sibling helper fails.

``fallback_text`` (F31 AC1h S1) mints fixed engine-free text that stays after the legacy text is
gone, so its sites are not counted. They are held to a literal-only rule instead: the argument is
one string constant. ``FallbackText`` may appear only in an annotation. For all four names the only
accepted binding is ``from decoy._safe_messages import <name>`` with no alias; a name that resolves
to another module (a re-export) or to nothing is a hard failure.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import NamedTuple

from tests.sentry.io_policy import Bindings, bindings, qualified

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "src" / "decoy"
SAFE_PATH = "src/decoy/_safe_messages.py"
SAFE_MODULE = "decoy._safe_messages"
MINT = f"{SAFE_MODULE}.legacy_text"
MARKER = f"{SAFE_MODULE}.LegacyText"
FIXED = f"{SAFE_MODULE}.fallback_text"
FALLBACK = f"{SAFE_MODULE}.FallbackText"
NAMES = frozenset({"legacy_text", "LegacyText", "fallback_text", "FallbackText"})
SKIP_FIELDS = frozenset({"type_params", "type_comment", "kind"})
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
# The `_PreflightAccumulator` methods whose second argument is the check text.
CHECK_SINKS = frozenset({"add_pass", "add_warn", "add_fail"})

WHY = (
    "plain error text not yet typed at its source, recorded when the legacy text ratchet landed "
    "(F31 AC1h S0, approved by the owner on 2026-12-15); type the text and delete this entry, "
    "never raise it"
)


class HardFailure(Exception):
    """A use of the marker the scanner cannot count. The lines name files and shapes only."""


class Mint(NamedTuple):
    path: str
    qualname: str
    region: ast.AST


def canon(node: object) -> object:
    """A Python-version-stable form of an AST: no position, no empty field, no type comment."""
    if isinstance(node, ast.AST):
        out: list[object] = [type(node).__name__]
        for field in node._fields:
            value = getattr(node, field, None)
            if field in SKIP_FIELDS or value is None or (isinstance(value, list) and not value):
                continue
            out.append([field, canon(value)])
        return out
    if isinstance(node, list):
        return [canon(item) for item in node]
    return [type(node).__name__, repr(node)]


def _without_docstring(node: ast.AST) -> ast.AST:
    body = getattr(node, "body", None)
    if (
        isinstance(node, (*DEFS, ast.ClassDef))
        and body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        copy = type(node)(**{f: getattr(node, f) for f in node._fields if hasattr(node, f)})
        copy.body = body[1:]  # type: ignore[attr-defined]
        return copy
    return node


def digest(region: ast.AST) -> str:
    text = json.dumps(canon(_without_docstring(region)), separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class _Ctx(NamedTuple):
    bound: Bindings
    classes: tuple[str, ...]
    outer: ast.AST | None
    outer_qual: str
    params: frozenset[str]
    stmt: ast.AST | None
    annotation: bool
    ancestors: tuple[ast.AST, ...]


def _param_names(node: ast.AST) -> frozenset[str]:
    args = node.args  # type: ignore[attr-defined]
    named = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return frozenset(a.arg for a in named if a is not None)


def _compare_operand(ancestors: tuple[ast.AST, ...]) -> bool:
    return isinstance(ancestors[-1], ast.Compare) or (
        isinstance(ancestors[-1], ast.Tuple)
        and len(ancestors) > 1
        and isinstance(ancestors[-2], ast.Compare)
    )


def _is_reduction(node: ast.AST, ancestors: tuple[ast.AST, ...]) -> bool:
    """`return (<mint>, (str(self),))`, exactly. The caller binds `node` to its mint and def."""
    pair = ancestors[-1]
    if not (isinstance(pair, ast.Tuple) and len(pair.elts) == 2 and pair.elts[0] is node):
        return False
    inner = pair.elts[1]
    call = inner.elts[0] if isinstance(inner, ast.Tuple) and len(inner.elts) == 1 else None
    return (
        isinstance(ancestors[-2], ast.Return)
        and isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "str"
        and len(call.args) == 1
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id == "self"
        and not call.keywords
    )


def _implementation(ctx: _Ctx, name: str, node: ast.AST) -> bool:
    """The few forms `decoy._safe_messages` itself needs; each is bound to its enclosing def."""
    qual, up = ctx.outer_qual, ctx.ancestors
    if name == MARKER:
        if qual == "legacy_text" and isinstance(up[-1], ast.Call) and up[-1].func is node:
            args = up[-1].args
            return len(args) == 2 and isinstance(args[1], ast.Name) and args[1].id == "_KEY"
        names = {"legacy_text", "is_legacy", "checked_fallback"}
        return qual in names and _compare_operand(up)
    if name == FALLBACK:
        if qual == "fallback_text" and isinstance(up[-1], ast.Call) and up[-1].func is node:
            args = up[-1].args
            return len(args) == 2 and isinstance(args[1], ast.Name) and args[1].id == "_KEY"
        names = {
            "fallback_text",
            "legacy_text",
            "checked_fallback",
            "checked_for_sink",
            "fallback_of",
        }
        return qual in names and _compare_operand(up)
    if name == FIXED:
        return qual == "FallbackText.__reduce__" and _is_reduction(node, up)
    return qual == "_Marked.__reduce__" and _is_reduction(node, up)


class _Scan:
    def __init__(self, path: str) -> None:
        self.path = path
        self.mints: list[Mint] = []
        self.failures: list[str] = []

    def fail(self, ctx: _Ctx, shape: str) -> None:
        self.failures.append(f"{self.path}::{ctx.outer_qual or '<module>'}: {shape}")

    def run(self, tree: ast.Module) -> None:
        bound = bindings(tree)
        if self.path == SAFE_PATH:
            bound = {
                **bound,
                "legacy_text": MINT,
                "LegacyText": MARKER,
                "fallback_text": FIXED,
                "FallbackText": FALLBACK,
            }
        self.visit(tree, _Ctx(bound, (), None, "", frozenset(), None, False, ()))

    def visit(self, node: ast.AST, ctx: _Ctx) -> None:
        self.check(node, ctx)
        inner = self.enter(node, ctx)
        for field, value in ast.iter_fields(node):
            annotated = ctx.annotation or field in {"annotation", "returns"}
            top = isinstance(node, (ast.Module, ast.ClassDef)) and field == "body"
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    sub = inner._replace(annotation=annotated)
                    self.visit(
                        child, sub._replace(stmt=child) if top and ctx.outer is None else sub
                    )

    def check(self, node: ast.AST, ctx: _Ctx) -> None:
        if isinstance(node, ast.ImportFrom) and node.module == SAFE_MODULE:
            for alias in node.names:
                if alias.name == "*" or (alias.asname and alias.name in NAMES):
                    self.fail(ctx, "aliased or star import of the marker module")
        if isinstance(node, ast.Constant) and node.value in {"legacy_text", "fallback_text"}:
            self.fail(ctx, "the mint named by a string")
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            self.reference(node, ctx)
        if isinstance(node, ast.Call):
            self.literal_to_check_sink(node, ctx)

    def literal_to_check_sink(self, call: ast.Call, ctx: _Ctx) -> None:
        """A string literal is plain text; the preflight accumulator takes typed text only."""
        func = call.func
        if not (isinstance(func, ast.Attribute) and func.attr in CHECK_SINKS):
            return
        args = [*call.args[1:2], *(k.value for k in call.keywords if k.arg == "message")]
        if any(isinstance(a, (ast.Constant, ast.JoinedStr)) for a in args):
            self.fail(ctx, "a string literal passed to a preflight check")

    @staticmethod
    def enter(node: ast.AST, ctx: _Ctx) -> _Ctx:
        """The context for the children of `node`: its scope, bindings and parameters."""
        inner = ctx._replace(ancestors=(*ctx.ancestors, node))
        if isinstance(node, (*DEFS, ast.Lambda)):
            inner = inner._replace(
                bound={**ctx.bound, **bindings(node)}, params=ctx.params | _param_names(node)
            )
            if isinstance(node, DEFS) and ctx.outer is None:
                qual = ".".join((*ctx.classes, node.name))
                inner = inner._replace(outer=node, outer_qual=qual)
        elif isinstance(node, ast.ClassDef):
            inner = inner._replace(
                bound={**ctx.bound, **bindings(node)}, classes=(*ctx.classes, node.name)
            )
        return inner

    def reference(self, node: ast.Name | ast.Attribute, ctx: _Ctx) -> None:
        last = node.id if isinstance(node, ast.Name) else node.attr
        if last not in NAMES:
            return
        name = qualified(node, ctx.bound)
        if name != f"{SAFE_MODULE}.{last}":
            self.fail(ctx, "a marker name not imported from the marker module")
            return
        parent = ctx.ancestors[-1]
        if self.path == SAFE_PATH and _implementation(ctx, name, node):
            return
        if name in {MARKER, FALLBACK} and ctx.annotation:
            return
        if isinstance(parent, ast.Call) and parent.func is node:
            if name == MINT:
                self.mint(parent, ctx)
                return
            if name == FIXED:
                self.fixed(parent, ctx)
                return
        self.fail(ctx, "the marker used other than as a direct mint call or an annotation")

    def fixed(self, call: ast.Call, ctx: _Ctx) -> None:
        """A `fallback_text` site is not counted, but its argument must be one string literal."""
        arg = call.args[0] if len(call.args) == 1 else None
        literal = isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        if not literal or call.keywords:
            self.fail(ctx, "fallback_text takes exactly one string literal")

    def mint(self, call: ast.Call, ctx: _Ctx) -> None:
        arg = call.args[0] if len(call.args) == 1 else None
        if arg is None or call.keywords or isinstance(arg, ast.Starred):
            self.fail(ctx, "a mint takes exactly one positional argument")
        elif isinstance(arg, ast.Name) and arg.id in ctx.params:
            self.fail(ctx, "a mint of a bare parameter")
        if ctx.outer is not None:
            self.mints.append(Mint(self.path, ctx.outer_qual, ctx.outer))
            return
        stmt = ctx.stmt
        target = (
            stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else None
        )
        target = stmt.target if isinstance(stmt, ast.AnnAssign) else target
        if not isinstance(target, ast.Name) or stmt is None:
            self.fail(ctx, "a mint outside a def must be a single-name assignment")
            return
        self.mints.append(Mint(self.path, ".".join((*ctx.classes, f"<{target.id}>")), stmt))


def scan_trees(trees: dict[str, ast.Module]) -> dict[str, int]:
    """Key to mint count for the given modules (path to tree), or ``HardFailure``."""
    counts: dict[str, int] = {}
    failures: list[str] = []
    for path, tree in sorted(trees.items()):
        scan = _Scan(path)
        scan.run(tree)
        failures.extend(scan.failures)
        for m in scan.mints:
            key = f"{m.path}::{m.qualname}::{digest(m.region)}"
            counts[key] = counts.get(key, 0) + 1
    if failures:
        raise HardFailure("\n".join(sorted(set(failures))))
    return dict(sorted(counts.items()))


def load(src: Path = SRC, base: Path = ROOT) -> dict[str, ast.Module]:
    return {
        p.relative_to(base).as_posix(): ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(src.rglob("*.py"))
        if "__pycache__" not in p.parts
    }


def census(src: Path = SRC, base: Path = ROOT) -> dict[str, int]:
    return scan_trees(load(src, base))


def reasons() -> dict[str, str]:
    """Baseline source for the registry test: the keys of the live census."""
    return {key: WHY for key in census()}


# ---- table B: where each error sink checks its text ---------------------------------------------

_OUT = "src/decoy/ui/output.py"
_RES = "src/decoy/cli/run/_result.py"
_PRE = "src/decoy/cli/preflight/_result.py"
_GATE = "src/decoy/cli/gate/_layers.py"


class Row(NamedTuple):
    path: str
    qualname: str
    params: tuple[str, ...]
    via: str  # "check", or the name of the delegate that must receive each param


TABLE_B = (
    Row(_OUT, "emit_error", ("message", "hint"), "check"),
    Row(_OUT, "emit_crash_text", ("message", "hint", "traceback_note"), "check"),
    Row(_OUT, "emit_crash_document", ("message",), "check"),
    Row(_OUT, "emit_crash_document", ("shown",), "emit_error"),
    Row(_RES, "report_error", ("text", "hint", "human_line.text"), "check"),
    Row(_RES, "finish_error", ("text", "**kwargs"), "report_error"),
    Row("src/decoy/cli/ci.py", "_refuse", ("message",), "check"),
    Row("src/decoy/distribution/first_install.py", "_refuse", ("reason",), "check"),
    Row(_PRE, "_checked", ("message",), "check"),
    Row(_PRE, "_CheckResult.__post_init__", ("self.message",), "_checked"),
    *(
        Row(_PRE, f"_PreflightAccumulator.{name}", ("message",), "_CheckResult")
        for name in ("add_pass", "add_warn", "add_fail")
    ),
    Row(
        "src/decoy/cli/lang/_shared.py",
        "Problem.__post_init__",
        ("self.text", "self.hint"),
        "check",
    ),
    Row(_GATE, "GateFinding.text", ("self.message",), "check"),
    Row(_GATE, "GateFinding.__post_init__", ("self.hint",), "check"),
)
CHECKERS = frozenset(
    {
        "decoy._safe_messages.checked",
        "decoy._safe_messages.checked_for_sink",
    }
)


def _find(tree: ast.Module, qualname: str) -> ast.AST | None:
    scope: ast.AST | None = tree
    for part in qualname.split("."):
        found = [
            n
            for n in getattr(scope, "body", [])
            if isinstance(n, (*DEFS, ast.ClassDef)) and n.name == part
        ]
        scope = found[0] if found else None
        if scope is None:
            return None
    return scope


def _is_wanted(call: ast.Call, via: str, bound: Bindings) -> bool:
    """A call of the checker by its qualified import name, or of the named delegate.

    The checker is matched on what it resolves to, so `other.checked(x)` is not the checker."""
    if via == "check":
        return qualified(call, bound) in CHECKERS
    func = call.func
    if isinstance(func, ast.Name):
        return func.id == via and func.id not in bound  # a same-module name, not an import
    return (
        isinstance(func, ast.Attribute)
        and func.attr == via
        and isinstance(func.value, ast.Name)
        and func.value.id == "self"
    )


def _reaches(call: ast.Call, param: str) -> bool:
    if param == "**kwargs":
        return any(k.arg is None and ast.unparse(k.value) == "kwargs" for k in call.keywords)
    args = [*call.args, *(k.value for k in call.keywords)]
    return any(
        ast.unparse(n) == param for a in args for n in ast.walk(a) if isinstance(n, ast.expr)
    )


def table_b_problems(trees: dict[str, ast.Module]) -> list[str]:
    """One line per row param that no call of the checker (or the named delegate) receives."""
    out = []
    for row in TABLE_B:
        node = _find(trees[row.path], row.qualname) if row.path in trees else None
        if node is None:
            out.append(f"{row.path}::{row.qualname}: sink not found")
            continue
        bound = {**bindings(trees[row.path]), **bindings(node)}
        calls = [
            n for n in ast.walk(node) if isinstance(n, ast.Call) and _is_wanted(n, row.via, bound)
        ]
        out.extend(
            f"{row.path}::{row.qualname}: {p} does not reach {row.via}"
            for p in row.params
            if not any(_reaches(c, p) for c in calls)
        )
    return out
