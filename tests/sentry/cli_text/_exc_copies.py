"""The copy rules: where CLI code copies exception text into another value (F31 AC3a).

An exception name is an ``except ... as NAME`` binding, or a function parameter named like an
exception (``exc``, ``err``, ``e``, ``error``, ``ex``, ``exception``, ``cause``, ``inner``) or
annotated with an exception type. A copy is ``str()``, ``repr()`` or ``format()`` of that name,
an f-string ``{NAME}`` or ``{NAME!r}``, ``% NAME``, a text attribute (``NAME.args``,
``NAME.message``), or a traceback formatter. These rules are ported from the F31 audit script
(`E:docs/plans/evidence/2026-11-24-f31-audit/copies.py` in the engine repository) and from the engine scanner
``tests/sentry/safe_output/_copies.py`` (AE4). The CLI cannot import the engine test tree.

Two buckets are counted apart so the audit figure stays comparable:

- ``audit``: the shapes the F31 audit counted (binding is ``except`` or ``param``);
- ``extra``: three log forms that put the traceback or its text in a log record:
  ``logger.exception(...)`` inside a handler, a log call with a truthy ``exc_info=`` and a log
  call with ``stack_info=True``.

Not copies: ``type(exc).__name__``, ``exc.code``, ``isinstance``, ``raise ... from exc`` and
``exc`` passed whole to ``label_of``, ``message_of``, ``render_failure``, ``safe_error_label``
or ``class_label``.

Output is a location (file, function) and rule labels, never message text. The key has no line
number, so a moved line changes nothing.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"

PARAM_NAMES = frozenset({"exc", "err", "e", "error", "ex", "exception", "cause", "inner"})
TEXT_ATTRS = frozenset(
    {
        "args",
        "message",
        "msg",
        "detail",
        "details",
        "raw_message",
        "stderr",
        "stdout",
        "problem_mark",
        "note",
        "text",
        "reason_text",
        "description",
        "strerror",
        "filename",
        "filename2",
        "doc",
        "pos",
        "context_mark",
    }
)
TERMINAL = frozenset(
    {
        "emit_error",
        "_emit_error",
        "emit_json",
        "echo",
        "secho",
        "print",
        "write",
        "fail",
        "add_fail",
        "print_error",
        "print_warning",
    }
)
LOG = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
)
TRACEBACK = frozenset(
    {"format_exc", "format_exception", "print_exc", "format_exception_only", "print_exception"}
)
FORMATTERS = frozenset({"str", "repr", "format"})
LOG_BINDING = "log"

_WHY = (
    "legacy copy of exception text recorded when the F31 copy ratchet landed; "
    "render the cause by type or label and delete this entry, never raise it"
)


class Copy(NamedTuple):
    file: str
    line: int
    form: str
    binding: str
    sink: str
    func: str = "<module>"

    @property
    def bucket(self) -> str:
        return "extra" if self.binding == LOG_BINDING else "audit"

    @property
    def key(self) -> str:
        """Stable, value-free site key: ``file::function::form::sink``. No line, no text."""
        return f"{self.file}::{self.func}::{self.form}::{self.sink}"


def _exc_annotation(node: ast.expr | None) -> bool:
    if node is None:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        # A quoted annotation: parse the string, so the quotes never hide the type name.
        try:
            return _exc_annotation(ast.parse(node.value.strip(), mode="eval").body)
        except SyntaxError:
            return False
    text = ast.unparse(node)
    return any(
        part.endswith(("Error", "Exception")) or part == "BaseException"
        for part in text.replace("|", " ").replace("[", " ").replace("]", " ").split()
    )


def _is_log_call(node: ast.AST) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return False
    return node.func.attr in LOG and "log" in ast.unparse(node.func).lower()


def _sink(stack: list[ast.AST]) -> str:
    for node in reversed(stack):
        if isinstance(node, ast.Raise):
            return "raise"
        if isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            last = func.split(".")[-1]
            if _is_log_call(node):
                return "log"
            if last in TERMINAL or func.endswith("console.print"):
                return "terminal"
        if isinstance(node, ast.Return):
            return "return"
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            return "assign"
        if isinstance(node, ast.Dict):
            return "dict"
    return "other"


def import_aliases(tree: ast.AST) -> dict[str, str]:
    """Local name to the dotted name it imports: ``tb`` to ``traceback``, ``ff`` to
    ``traceback.format_exc``. Every import in the module counts, wherever it sits."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                found[a.asname or a.name.split(".")[0]] = (
                    a.name if a.asname else a.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for a in node.names:
                found[a.asname or a.name] = f"{node.module}.{a.name}"
    return found


def _resolve(func: str, aliases: dict[str, str]) -> str:
    """The callee text with its first name replaced by what it imports."""
    head, _, rest = func.partition(".")
    full = aliases.get(head)
    if full is None:
        return func
    return f"{full}.{rest}" if rest else full


def _is_bound(node: ast.AST, bound: dict[str, str]) -> bool:
    return isinstance(node, ast.Name) and node.id in bound


def _form(node: ast.AST, bound: dict[str, str], aliases: dict[str, str]) -> tuple[str, str] | None:
    if isinstance(node, ast.Call):
        func = ast.unparse(node.func)
        if func in FORMATTERS and node.args and _is_bound(node.args[0], bound):
            return f"{func}(exc)", bound[node.args[0].id]  # type: ignore[attr-defined]
        if _resolve(func, aliases).split(".")[-1] in TRACEBACK:
            return "traceback", "except"
    if isinstance(node, ast.FormattedValue) and _is_bound(node.value, bound):
        return "f{exc}", bound[node.value.id]  # type: ignore[attr-defined]
    if isinstance(node, ast.Attribute) and _is_bound(node.value, bound) and node.attr in TEXT_ATTRS:
        return f"exc.{node.attr}", bound[node.value.id]  # type: ignore[attr-defined]
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Mod)
        and _is_bound(node.right, bound)
    ):
        return "%exc", bound[node.right.id]  # type: ignore[attr-defined]
    return None


def _in_handler(stack: list[ast.AST]) -> bool:
    """Whether the nearest enclosing function (or module) of the node sits inside a handler."""
    for node in reversed(stack):
        if isinstance(node, ast.ExceptHandler):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return False
    return False


def _falsey(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and not value.value


def _final_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else ""


def _log_forms(node: ast.AST, stack: list[ast.AST]) -> list[str]:
    """The ``extra`` forms of one call that puts a traceback or stack into a record.

    The rule does not depend on the receiver or the method name: any call with a truthy
    ``exc_info=`` or ``stack_info=True``, and any call whose final name is ``exception`` inside
    a handler.
    """
    if not isinstance(node, ast.Call):
        return []
    forms = []
    if _final_name(node.func) == "exception" and _in_handler(stack):
        forms.append("logger.exception")
    for kw in node.keywords:
        if kw.arg == "exc_info" and not _falsey(kw.value):
            forms.append("exc_info")
        if kw.arg == "stack_info" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            forms.append("stack_info")
    return forms


ALIAS_BINDING = "alias"
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """Nodes of one function (or module) body, not those of a nested function or lambda."""
    todo = list(ast.iter_child_nodes(scope))
    while todo:
        node = todo.pop()
        yield node
        if not isinstance(node, _SCOPES):
            todo.extend(ast.iter_child_nodes(node))


def _target_names(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, (ast.Tuple, ast.List)):
        return set().union(*(_target_names(e) for e in node.elts)) if node.elts else set()
    if isinstance(node, ast.Starred):
        return _target_names(node.value)
    return set()


def _pair(target: ast.expr, value: ast.expr) -> list[tuple[set[str], ast.expr]]:
    """Pair a target with its value. A tuple or list target against a literal of the same
    length, with no star on either side, pairs by position (``saved, code = exc, 2`` marks
    ``saved`` only). Any other shape (``a, b = exc``, a starred target) marks every target."""
    if (
        isinstance(target, (ast.Tuple, ast.List))
        and isinstance(value, (ast.Tuple, ast.List))
        and len(target.elts) == len(value.elts)
        and not any(isinstance(e, ast.Starred) for e in [*target.elts, *value.elts])
    ):
        return [p for t, v in zip(target.elts, value.elts, strict=True) for p in _pair(t, v)]
    return [(_target_names(target), value)]


def _bindings(scope: ast.AST, only: set[str] | None = None) -> list[tuple[set[str], ast.expr]]:
    """``(target names, value)`` of every plain, annotated and walrus assignment in the scope.

    A nested function adds its own assignments to names it declares ``nonlocal``, so a closure
    that stores the exception in the outer function's variable is followed too.
    """
    out: list[tuple[set[str], ast.expr]] = []
    for node in _own_nodes(scope):
        pairs: list[tuple[set[str], ast.expr]] = []
        if isinstance(node, ast.Assign):
            for target in node.targets:
                pairs.extend(_pair(target, node.value))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            pairs.extend(_pair(node.target, node.value))
        elif isinstance(node, ast.NamedExpr):
            pairs.extend(_pair(node.target, node.value))
        for names, value in pairs:
            names = names if only is None else names & only
            if names:
                out.append((names, value))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            declared = {n for s in _own_nodes(node) if isinstance(s, ast.Nonlocal) for n in s.names}
            if declared:
                out.extend(_bindings(node, declared))
    return out


def _holds_exception(value: ast.expr, known: set[str]) -> bool:
    if isinstance(value, ast.Name):
        return value.id in known
    if isinstance(value, ast.NamedExpr):
        return _holds_exception(value.value, known)
    if isinstance(value, (ast.Tuple, ast.List)):
        return any(_holds_exception(e, known) for e in value.elts)
    return False


def _alias_bound(
    scope: ast.AST,
    bound: dict[str, str],
) -> dict[str, str]:
    """Names that hold an exception by assignment: ``failure = exc``, ``b = a``, ``x, y = exc, 1``.

    Run to a fixed point, so a chain counts. Seeded by the names already bound (handler names of
    this scope, exception parameters, names of an enclosing function). The copies of such a name
    count anywhere in the function, not only inside the handler.
    """
    known = set(bound) | {
        n.name for n in ast.walk(scope) if isinstance(n, ast.ExceptHandler) and n.name
    }
    pairs = _bindings(scope)
    found: dict[str, str] = {}
    changed = True
    while changed:
        changed = False
        for names, value in pairs:
            if _holds_exception(value, known):
                for name in names - known:
                    known.add(name)
                    found[name] = ALIAS_BINDING
                    changed = True
    return found


def _visit(
    node: ast.AST,
    bound: dict[str, str],
    stack: list[ast.AST],
    rel: str,
    aliases: dict[str, str],
    func: str = "<module>",
) -> Iterator[Copy]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        bound = dict(bound)
        args = node.args
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            if arg.arg in PARAM_NAMES or _exc_annotation(arg.annotation):
                bound[arg.arg] = "param"
            else:
                bound.pop(arg.arg, None)
        if not isinstance(node, ast.Lambda):
            bound = {**_alias_bound(node, bound), **bound}
        name = getattr(node, "name", "<lambda>")
        func = name if func == "<module>" else f"{func}.{name}"
    elif isinstance(node, ast.ClassDef):
        func = node.name if func == "<module>" else f"{func}.{node.name}"
    if isinstance(node, ast.ExceptHandler) and node.name:
        bound = {**bound, node.name: "except"}
    line = getattr(node, "lineno", 0)
    hit = _form(node, bound, aliases)
    if hit:
        yield Copy(rel, line, hit[0], hit[1], _sink(stack), func)
    for form in _log_forms(node, stack):
        yield Copy(rel, line, form, LOG_BINDING, "log", func)
    for child in ast.iter_child_nodes(node):
        yield from _visit(child, bound, [*stack, node], rel, aliases, func)


def scan_source(source: str, rel: str = "<memory>") -> list[Copy]:
    """Every exception-text copy in one module's source."""
    tree = ast.parse(source)
    return list(_visit(tree, _alias_bound(tree, {}), [], rel, import_aliases(tree)))


def scan_tree(root: Path = SRC) -> list[Copy]:
    """Every copy under ``root``, files in sorted order, paths relative to ``root``."""
    copies: list[Copy] = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        copies.extend(scan_source(path.read_text("utf-8"), path.relative_to(root).as_posix()))
    return copies


def census(copies: list[Copy]) -> dict[str, int]:
    """Site key to how many copies share it. This is what the baseline records, as ``max``."""
    counts: dict[str, int] = {}
    for copy in copies:
        counts[copy.key] = counts.get(copy.key, 0) + 1
    return dict(sorted(counts.items()))


def audit_census(copies: list[Copy]) -> dict[str, int]:
    return census([c for c in copies if c.bucket == "audit"])


def reasons() -> dict[str, str]:
    """Baseline source for the registry test: the keys of the live ``audit`` bucket."""
    return {key: _WHY for key in audit_census(scan_tree())}
