"""AT-W3: `packaging_tools/release_codes.py` is the one registry of release refusal codes.

An AST walk finds every code the release modules emit. Each emitted code is a registry member, and
each member is emitted somewhere, so the registry can neither miss a code nor keep a dead one.
"""

from __future__ import annotations

import ast
import enum
import re
from pathlib import Path

import pytest
from packaging_tools import release_codes

ROOT = Path(__file__).resolve().parents[3]
# Modules that emit release codes. A later slice that adds one adds its glob here.
WALKED = (
    "packaging_tools/candidate.py",
    "packaging_tools/release_expectations.py",
    "packaging_tools/smoke_install.py",
    "packaging_tools/_verified_install.py",
    "packaging_tools/channel_document.py",
    "packaging_tools/release_evidence.py",
    "packaging_tools/release_inventory.py",
    "packaging_tools/build_bundle.py",
    "packaging_tools/release_net.py",
    "packaging_tools/signed_checks.py",
    "packaging_tools/_test_channel.py",
    "packaging_tools/smoke_*.py",
    "packaging_tools/smoke/*.py",
    "scripts/release/_rel_*.py",
    "scripts/release/rel_commands/*.py",
)
# Files that raise their codes as `ValueError("<code>")` instead of `StepFailed`.
VALUE_ERROR_FILES = {
    "candidate.py",
    "release_expectations.py",
    "channel_document.py",
    "release_evidence.py",
    "release_inventory.py",
}
SHAPE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)+")
_FAIL_LINE = re.compile(r"\bFAIL (\w+)")


def emitted_codes(source: str, *, value_error: bool) -> set[str]:
    """Codes one module emits: `StepFailed("code")`, in `VALUE_ERROR_FILES` also `ValueError("code")`,
    and the `FAIL code` lines the smoke harness writes itself."""
    emitters = {"StepFailed"} | ({"ValueError"} if value_error else set())
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in emitters
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            found.add(node.args[0].value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.update(m for m in _FAIL_LINE.findall(node.value) if SHAPE.fullmatch(m))
    return found


def walked_files() -> list[Path]:
    seen: dict[Path, None] = {}
    for pattern in WALKED:
        for path in sorted(ROOT.glob(pattern)):
            seen[path] = None
    return list(seen)


def registry() -> set[str]:
    return {m.value for m in release_codes.ReleaseCode}


def live_emitted() -> set[str]:
    found: set[str] = set()
    for path in walked_files():
        found |= emitted_codes(
            path.read_text(encoding="utf-8"), value_error=path.name in VALUE_ERROR_FILES
        )
    return found


def test_the_walk_reaches_the_release_modules() -> None:
    names = {p.name for p in walked_files()}
    assert {"candidate.py", "smoke_install.py"} <= names


def test_every_emitted_code_is_a_registry_member() -> None:
    assert live_emitted() - registry() == set()


def test_every_registry_member_is_emitted_somewhere() -> None:
    assert registry() - live_emitted() == set()


def test_the_registry_is_a_closed_enum_of_unique_code_shaped_names() -> None:
    assert issubclass(release_codes.ReleaseCode, enum.Enum)
    members = list(release_codes.ReleaseCode)
    assert members, "an empty registry guards nothing"
    for member in members:
        assert member.value == member.name, member
        assert SHAPE.fullmatch(member.value), member
    assert len({m.value for m in members}) == len(members)


@pytest.mark.parametrize(
    ("source", "value_error", "expected"),
    [
        ('raise StepFailed("smoke_new_code")', False, {"smoke_new_code"}),
        ('raise ValueError("candidate_new")', True, {"candidate_new"}),
        ('raise ValueError("internal")', False, set()),
        ('_err(f"{s}: FAIL smoke_other ({e})")', False, {"smoke_other"}),
        ('_err(f"{step}: FAIL {failure.code}")', False, set()),
        ("raise StepFailed(code)", False, set()),
    ],
    ids=[
        "step-failed",
        "candidate-value-error",
        "other-value-error",
        "fail-line",
        "dynamic",
        "var",
    ],
)
def test_the_walker_finds_each_emit_form(
    source: str, value_error: bool, expected: set[str]
) -> None:
    assert emitted_codes(source, value_error=value_error) == expected


def test_a_seeded_unregistered_code_and_a_seeded_dead_member_are_both_caught() -> None:
    seeded = 'raise StepFailed("smoke_not_in_the_registry")'
    assert emitted_codes(seeded, value_error=False) - registry() == {"smoke_not_in_the_registry"}
    dead = registry() | {"never_emitted_code"}
    assert dead - live_emitted() == {"never_emitted_code"}
