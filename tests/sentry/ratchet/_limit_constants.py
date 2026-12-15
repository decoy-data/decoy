"""The scalar bounds the sentries read, and the one reader that returns their live values.

``LIMITS`` maps ``(test file under tests/sentry, constant)`` to ``"max"`` (a cap) or ``"min"``
(a floor). The ``sentry-limits`` baseline mirrors it, so the ratchet sees a raised cap or a
lowered floor like any other loosened bound. Read by ``_baseline_sources.py``. Ported from
decoy-engine ``tests/sentry/ratchet/_limit_constants.py`` (RG-E2), reduced to the CLI's rows.
"""

from __future__ import annotations

import ast

# Each row names the line that compares against the constant (checked when it was added).
LIMITS: dict[tuple[str, str], str] = {
    ("layout/test_module_size.py", "LIMIT"): "max",  # a module over it needs an allowlist row
    ("layout/test_package_fanout.py", "LIMIT"): "max",  # direct-module cap per package
    ("release/test_retired_name_residual.py", "MANIFEST_FLOOR"): "min",  # `>=` floor on entries
    ("release/test_tag_census.py", "FLOOR"): "min",  # `>=` floor on the tags found
    ("cli_text/test_exit_code_docs.py", "MIN_CODES"): "min",  # `>=` floor on documented codes
    ("layout/test_run_package_shape.py", "MAX_LINES"): "max",  # `>` cap on lines per run module
    ("layout/test_run_package_shape.py", "MAX_RUN_STATEMENTS"): "max",  # `>` cap on run() body
    ("ratchet/_integrity.py", "MIN_REASON"): "min",  # a reason under it fails
}

DIRECTIONS = ("max", "min")
REFUSED = "must be one module-level NAME = <int> statement"


def direction_problems(limits: dict[tuple[str, str], str]) -> list[str]:
    """Rows whose direction is neither ``max`` nor ``min``: such a row would drop out of both
    numeric maps and leave the baseline entry unchecked."""
    return [
        f"{file}::{name}: direction {kind!r} is not one of {', '.join(DIRECTIONS)}"
        for (file, name), kind in sorted(limits.items())
        if kind not in DIRECTIONS
    ]


def key_of(file: str, constant: str) -> str:
    return f"{file}::{constant}"


def _binds(node: ast.AST) -> tuple[str, ...]:
    """Names ``node`` itself binds: a stored or deleted name, ``def``, ``class``, import alias,
    ``except ... as`` target, match capture, ``global``/``nonlocal`` declaration or parameter."""
    if isinstance(node, ast.Name):
        return (node.id,) if isinstance(node.ctx, (ast.Store, ast.Del)) else ()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return (node.name,)
    if isinstance(node, ast.alias):
        return (node.asname or node.name.split(".")[0],)
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return (node.name,) if node.name else ()
    if isinstance(node, ast.MatchMapping):
        return (node.rest,) if node.rest else ()
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return tuple(node.names)
    if isinstance(node, ast.arg):
        return (node.arg,)
    return ()


def _literal(value: ast.expr | None) -> int | None:
    """The int of ``<int>`` or ``-<int>``; ``None`` for a bool or any other expression."""
    sign = 1
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.USub):
        value, sign = value.operand, -1
    if isinstance(value, ast.Constant) and type(value.value) is int:
        return sign * value.value
    return None


def read_int(source: str, constant: str) -> int:
    """The value of module-level ``NAME = <int>`` or ``NAME: int = <int>`` in ``source``, by ``ast``.

    Any other form raises ``ValueError`` with a fixed, value-free message: a bool (``True`` is an
    ``int`` to ``isinstance``), a non-literal, a second binding of the name anywhere in the module
    (a rebind, loop or ``with`` target, ``+=``, import, ``def``, ``global``), a wildcard import
    or a missing name. The module is never imported. The caller reads the file.
    """
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    if any(isinstance(n, ast.alias) and n.name == "*" for n in nodes):
        raise ValueError(f"{constant} {REFUSED}")
    if sum(constant in _binds(n) for n in nodes) != 1:
        raise ValueError(f"{constant} {REFUSED}")
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.annotation, ast.Name)
            and stmt.annotation.id == "int"
        ):
            target, value = stmt.target, stmt.value
        else:
            continue
        if isinstance(target, ast.Name) and target.id == constant:
            number = _literal(value)
            if number is not None:
                return number
    raise ValueError(f"{constant} {REFUSED}")
