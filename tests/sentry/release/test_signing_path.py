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


def test_the_receipt_has_one_writer_and_the_gate_one_caller() -> None:
    """Only `licence_gate` writes `LICENCE_REVIEW.json`, and only `assemble_stage` runs the gate, so a
    stage cannot carry a receipt that the check did not produce."""
    gate = ROOT / "packaging_tools" / "stage_licences.py"
    writers = [f"{p.name}:{fn}" for p in _sources() for fn in _callers("write_review_receipt", p)]
    assert writers == ["licence_receipt.py:licence_gate"]
    assert _callers("licence_gate", BUILD) == ["assemble_stage"]
    assert _outside_callers("licence_gate") == []
    assert gate.is_file()


def test_the_key_is_loaded_only_after_the_receipt_check_in_sign_set() -> None:
    source = (ROOT / "scripts" / "release" / "_rel_signset.py").read_text(encoding="utf-8")
    assert source.index("check_review_receipt(") < source.index("_rel_key.release_key()")


def test_the_payload_digest_has_one_writer_and_one_checker() -> None:
    """The receipt's `payload_sha256` is made by `payload_sha256` alone, and only the receipt writer
    and the signing check call it, so the two sides cannot hash different things."""
    callers = [f"{p.name}:{fn}" for p in _sources() for fn in _callers("payload_sha256", p)]
    assert sorted(callers) == [
        "licence_receipt.py:check_review_receipt",
        "licence_receipt.py:write_review_receipt",
    ]


def test_the_stage_licence_check_has_two_callers_the_gate_and_the_signing_check() -> None:
    """The signing check re-runs the read-only licence check the gate ran, so a stage damaged by
    accident after the gate is refused even when its receipt still matches."""
    callers = [f"{p.name}:{fn}" for p in _sources() for fn in _callers("verify_stage_licences", p)]
    assert sorted(callers) == [
        "licence_receipt.py:check_review_receipt",
        "licence_receipt.py:licence_gate",
    ]


def test_the_receipt_is_checked_before_either_signing_path_signs() -> None:
    """`finish_bundle` checks the receipt before it signs, and `sign_set` before it loads the key."""
    finish = ast.parse(BUILD.read_text(encoding="utf-8"))
    (body,) = [
        n for n in ast.walk(finish) if isinstance(n, ast.FunctionDef) and n.name == "finish_bundle"
    ]
    source = ast.get_source_segment(BUILD.read_text(encoding="utf-8"), body) or ""
    assert source.index("check_review_receipt(") < source.index("sign_bytes(")
    assert _outside_callers("check_review_receipt") == ["_rel_signset.py:sign_set"]
    assert _callers("check_review_receipt", BUILD) == ["finish_bundle"]


def test_only_finish_bundle_packs_a_bundle() -> None:
    """The hygiene check sits in `finish_bundle`, so no release path may write a bundle archive
    another way. The one other packer is the install smoke's refusal case: it removes files from a
    bundle that already passed and serves the result on loopback only."""
    assert _callers("_deterministic_tar_gz", BUILD) == ["finish_bundle"]
    assert _outside_callers("_deterministic_tar_gz") == ["smoke_install.py:_make_no_native_bundle"]


def test_build_bundle_has_no_key_loader_and_no_sign_flag() -> None:
    tree = ast.parse(BUILD.read_text(encoding="utf-8"))
    names = {getattr(n, "attr", None) or getattr(n, "id", None) for n in ast.walk(tree)}
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "load_private_key" not in names | imported
    assert "--sign" not in BUILD.read_text(encoding="utf-8")
