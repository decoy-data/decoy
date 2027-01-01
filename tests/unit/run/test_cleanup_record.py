"""One owner for the delivery-cleanup warning: its code, its text and its typed record."""

from __future__ import annotations

import ast
import types
from pathlib import Path

from decoy.cli.run import _context

RUN = Path(__file__).resolve().parents[3] / "src" / "decoy" / "cli" / "run"


def test_the_typed_text_is_the_recorded_text() -> None:
    # Two literals in one module (the scanner wants a literal for the typed form): they agree.
    assert str(_context.cleanup_typed()) == _context.CLEANUP_TEXT


def test_a_recorded_cleanup_reaches_the_failure_envelope_with_the_same_code_and_text() -> None:
    ctx = types.SimpleNamespace(
        _cli_warnings=[{"code": _context.CLEANUP_CODE, "message": _context.CLEANUP_TEXT}]
    )
    (warning,) = _context.with_cleanup(ctx, None)["warnings"]  # type: ignore[arg-type]
    assert str(warning["message"]) == _context.CLEANUP_TEXT
    assert str(warning["code"]) == _context.CLEANUP_CODE
    bare = types.SimpleNamespace(_cli_warnings=[])
    assert "warnings" not in _context.with_cleanup(bare, None)  # type: ignore[arg-type]


def test_no_other_run_module_spells_the_cleanup_code_or_text() -> None:
    owners = []
    for path in sorted(RUN.glob("*.py")):
        if path.name == "_context.py":
            continue
        code_is_listed_here = path.name == "_warning_codes.py"  # the registry of every warning code
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if (
                    node.value == _context.CLEANUP_CODE and not code_is_listed_here
                ) or node.value.startswith("delivery finished, but cleaning up"):
                    owners.append(f"{path.name}:{node.lineno}")
    assert owners == []
