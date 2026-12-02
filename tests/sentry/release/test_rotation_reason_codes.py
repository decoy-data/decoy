"""AT-UK1-16 (guard half): the seven runtime trust codes live only in `errors.TrustCode`.

Every other module under `src/decoy` reaches a code through the enum. A string constant equal to
one of the values is a copy, and a copy can drift from the registry.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import decoy
from decoy.distribution.errors import TrustCode

SRC = Path(decoy.__file__).resolve().parent
REGISTRY = "distribution/errors.py"
VALUES = frozenset(code.value for code in TrustCode)


def copies(root: Path) -> list[str]:
    """Every exact copy of a trust code as `path:line`, the registry file excepted."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel == REGISTRY:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value in VALUES:
                found.append(f"{rel}:{node.lineno}")
    return found


def test_the_registry_holds_the_seven_planned_codes() -> None:
    assert len(VALUES) == 7


def test_no_module_copies_a_code_literal() -> None:
    assert copies(SRC) == []


@pytest.mark.parametrize("value", sorted(VALUES))
def test_a_seeded_copy_is_found(tmp_path: Path, value: str) -> None:
    target = tmp_path / "cli" / "upgrade.py"
    target.parent.mkdir()
    target.write_text(f'CODE = "{value}"\n', encoding="utf-8")

    assert copies(tmp_path) == ["cli/upgrade.py:1"]


def test_the_registry_file_is_the_one_exception(tmp_path: Path) -> None:
    target = tmp_path / REGISTRY
    target.parent.mkdir(parents=True)
    target.write_text('CODE = "upgrade_key_revoked"\n', encoding="utf-8")

    assert copies(tmp_path) == []
