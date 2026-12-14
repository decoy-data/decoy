"""One supported way to a signed bundle: `_rel_inputs.stage`, then `finish_bundle`.

`build_bundle` has no signing flag and imports no key loader. `add_sbom` and `assemble_stage` have
one caller outside `build_bundle.py` (`_rel_inputs.stage`), so no other path can assemble a stage
and skip the SBOM and the native self-check. Inside `build_bundle.py` only `build_bundle()` (an
unsigned pack, used by the smoke) calls `assemble_stage`, and nothing calls `add_sbom`.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "packaging_tools" / "build_bundle.py"


def _sources() -> list[Path]:
    found = [*(ROOT / "packaging_tools").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    return [p for p in found if "/locks/" not in p.as_posix()]


def _callers(name: str, path: Path) -> list[str]:
    """Enclosing function of each call to ``name`` in ``path`` (by bare or dotted name)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef):
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Call):
                target = node.func
                called = getattr(target, "attr", None) or getattr(target, "id", None)
                if called == name:
                    found.append(function.name)
    return found


def _outside_callers(name: str) -> list[str]:
    return [f"{p.name}:{fn}" for p in _sources() if p != BUILD for fn in _callers(name, p)]


def test_add_sbom_and_assemble_stage_have_one_caller_outside_build_bundle() -> None:
    assert _outside_callers("add_sbom") == ["_rel_inputs.py:stage"]
    assert _outside_callers("assemble_stage") == ["_rel_inputs.py:stage"]


def test_inside_build_bundle_only_the_unsigned_pack_assembles_and_nothing_adds_an_sbom() -> None:
    assert _callers("assemble_stage", BUILD) == ["build_bundle"]
    assert _callers("add_sbom", BUILD) == []


def test_build_bundle_has_no_key_loader_and_no_sign_flag() -> None:
    tree = ast.parse(BUILD.read_text(encoding="utf-8"))
    names = {getattr(n, "attr", None) or getattr(n, "id", None) for n in ast.walk(tree)}
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "load_private_key" not in names | imported
    assert "--sign" not in BUILD.read_text(encoding="utf-8")
