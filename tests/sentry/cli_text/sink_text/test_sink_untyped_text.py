"""Sentry: places that still build plain error text; the count only goes down (F31 AC1h S0).

The rules are in ``_sink_text.py``. The pin is the registered baseline ``sink-untyped-text``: one
entry per mint region (``path::qualname::digest12``) with its mint count as ``max``. The baseline
was regenerated from the live scan with the owner's approval of 2026-12-15. The merge-base ratchet
(``scripts/dev/ratchet_check.py``) refuses a new key and a raised ``max``. This file compares the
live count of every key with the recorded one in both directions, pins the digest, runs the
scanner on scratch trees for each hard failure, and checks the table B boundaries.

Failure text names the file, the function and the shape. It never prints source text.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry import _ratchet
from tests.sentry.cli_text.sink_text import _sink_text as scanner

SENTRY_ID = "sink-untyped-text"
CANARY = "DECOY_CANARY_F31_AC1H_S0"
IMPORT = "from decoy._safe_messages import legacy_text\n"
REAL_SAFE = (scanner.ROOT / scanner.SAFE_PATH).read_text(encoding="utf-8")


def recorded() -> dict[str, int]:
    return {k: int(e["max"]) for k, e in _ratchet.load_allowlist(SENTRY_ID).items()}


def differences(live: dict[str, int], pinned: dict[str, int]) -> list[str]:
    """One line per key whose live count is not its recorded ``max``. Keys only, no source."""
    out = []
    for key in sorted(live.keys() | pinned.keys()):
        got, want = live.get(key, 0), pinned.get(key, 0)
        if got > want:
            out.append(f"{key}: {got} live, {want} recorded; new plain text")
        elif got < want:
            out.append(f"{key}: {got} live, {want} recorded; lower or delete the entry")
    return out


def tree(tmp_path: Path, files: dict[str, str], safe: str = REAL_SAFE) -> Path:
    """A scratch ``src/decoy`` with the real marker module and the given modules."""
    root = tmp_path / "src" / "decoy"
    for rel, body in {"_safe_messages.py": safe, **files}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return tmp_path


def keys(tmp_path: Path, body: str, safe: str = REAL_SAFE) -> dict[str, int]:
    base = tree(tmp_path, {"m.py": IMPORT + body}, safe)
    return scanner.census(base / "src" / "decoy", base)


def mine(found: dict[str, int]) -> list[str]:
    return [k for k in found if k.startswith("src/decoy/m.py::")]


def refused(tmp_path: Path, body: str, safe: str = REAL_SAFE) -> str:
    with pytest.raises(scanner.HardFailure) as caught:
        keys(tmp_path, body, safe)
    return str(caught.value)


# ---- R15: the baseline loads and equals the live tree, key by key and count by count ------------


def test_live_counts_equal_the_recorded_max_of_every_key() -> None:
    assert differences(scanner.census(), recorded()) == []


def test_every_entry_carries_an_integer_max_of_at_least_one() -> None:
    for key, entry in _ratchet.load_allowlist(SENTRY_ID).items():
        assert type(entry.get("max")) is int and entry["max"] >= 1, key


def test_every_reason_records_the_owner_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, entry in _ratchet.load_allowlist(SENTRY_ID).items():
        assert "decided 2026-12-15" in entry["reason"], key
    monkeypatch.setattr(scanner, "census", lambda: {"seeded": 1})
    assert "decided 2026-12-15" in scanner.reasons()["seeded"]


def test_the_baseline_and_keys_hold_no_source_text() -> None:
    for key in recorded():
        path, qual, digest = key.split("::")
        assert path.startswith("src/decoy/") and len(digest) == 12 and "(" not in qual, key


# ---- R13: the digest is pinned to hard-coded values on every CI lane ---------------------------

SOURCE = '''
@dec
def f(x, w):
    """doc"""
    a = f"{x!r:>{w}}"
    b = f"{x=}"
    c = f"{x:{w}.{w}}t"
    return legacy_text(a), b, c
class K:
    """k"""
    NAME = legacy_text("x")
    def m(self):
        return legacy_text("y")
'''
PINNED = {"f": "fd104b89b48d", "NAME": "f30659fc4ae4", "m": "3e17046af6d6"}


def test_r13_the_digest_of_fixed_source_equals_the_pinned_values() -> None:
    parsed = ast.parse(SOURCE)
    klass = parsed.body[1]
    assert scanner.digest(parsed.body[0]) == PINNED["f"]
    assert scanner.digest(klass.body[1]) == PINNED["NAME"]  # type: ignore[attr-defined]
    assert scanner.digest(klass.body[2]) == PINNED["m"]  # type: ignore[attr-defined]


def test_r13_a_docstring_a_line_move_and_a_comment_change_nothing() -> None:
    a = ast.parse('def f(x):\n    """one"""\n    return legacy_text("a")\n').body[0]
    b = ast.parse('\n\n# note\ndef f(x):\n    return legacy_text("a")  # c\n').body[0]
    assert scanner.digest(a) == scanner.digest(b)


# ---- R14: scratch trees --------------------------------------------------------------------------


def test_r14_a_mint_is_one_key_at_its_outermost_def(tmp_path: Path) -> None:
    body = "def f(exc):\n    def inner():\n        return legacy_text('x')\n    return inner\n"
    found = mine(keys(tmp_path, body))
    assert [k.split("::")[:2] for k in found] == [["src/decoy/m.py", "f"]]


def test_r14_a_class_constant_and_a_module_constant_are_named_by_target(tmp_path: Path) -> None:
    body = "A = legacy_text('a')\nclass C:\n    B: str = legacy_text('b')\n"
    names = sorted(k.split("::")[1] for k in mine(keys(tmp_path, body)))
    assert names == ["<A>", "C.<B>"]


def test_r14_a_new_mint_is_a_new_key_and_a_second_in_one_region_raises_the_count(
    tmp_path: Path,
) -> None:
    base = keys(tmp_path / "a", "def f():\n    return legacy_text('x')\n")
    more = keys(tmp_path / "b", "def f():\n    return legacy_text('x'), legacy_text('y')\n")
    two_defs = "def f():\n    return legacy_text('x')\ndef g():\n    return legacy_text('y')\n"
    other = keys(tmp_path / "c", two_defs)
    assert [more[k] for k in mine(more)] == [2]
    assert len(mine(other)) == 2 and len(mine(base)) == 1
    assert differences(more, base) != [] and differences(other, base) != []


def test_r14_a_raised_max_is_refused_by_the_ratchet() -> None:
    assert _ratchet.max_raised({"max": 2}, {"max": 1}) is True
    assert _ratchet.max_raised({"max": 1}, {"max": 1}) is False


def test_r14_changing_the_text_under_an_unchanged_mint_call_changes_the_key(
    tmp_path: Path,
) -> None:
    one = "def f(exc):\n    text = str(exc)\n    return legacy_text(text)\n"
    two = "def f(exc):\n    text = repr(exc)\n    return legacy_text(text)\n"
    assert mine(keys(tmp_path / "a", one)) != mine(keys(tmp_path / "b", two))


@pytest.mark.parametrize(
    "body",
    [
        "from decoy._safe_messages import legacy_text as lt\n",
        "from decoy._safe_messages import *\n",
        "make = legacy_text\n",
        "import functools\nP = functools.partial(legacy_text, 'x')\n",
        "def f(m):\n    return getattr(m, 'legacy_text')('x')\n",
        "from decoy._safe_messages import LegacyText\ndef f():\n    return LegacyText('x')\n",
        "def f(message):\n    return legacy_text(message)\n",
        "def f():\n    return legacy_text('a', 'b')\n",
        "def f():\n    return legacy_text(text='a')\n",
        "if True:\n    A = legacy_text('a')\n",
        "print(legacy_text('a'))\n",
        "import decoy._safe_messages as sm\nmake = sm.legacy_text\n",
    ],
)
def test_r14_each_hard_failure_shape_fails_without_printing_source(
    tmp_path: Path, body: str
) -> None:
    text = refused(tmp_path, body)
    assert "src/decoy/m.py" in text and "'x'" not in text and CANARY not in text


def test_r14_the_marker_module_accepts_only_its_own_forms(tmp_path: Path) -> None:
    sibling = REAL_SAFE + "\n\ndef sneaky(value):\n    return LegacyText(value, _KEY)\n"
    assert "_safe_messages.py::sneaky" in refused(tmp_path / "a", "", sibling)
    reduce = REAL_SAFE + "\n\ndef again(self):\n    return (legacy_text, (str(self),))\n"
    assert "_safe_messages.py::again" in refused(tmp_path / "b", "", reduce)


def test_r14_an_aliased_import_is_refused_even_when_never_called(tmp_path: Path) -> None:
    assert "aliased or star import" in refused(
        tmp_path, "from decoy._safe_messages import LegacyText as T\n"
    )


# ---- F7: `fallback_text` and `FallbackText` (F31 AC1h S1) -------------------------------------

FIXED_IMPORT = "from decoy._safe_messages import FallbackText, fallback_text\n"


def scan_files(tmp_path: Path, files: dict[str, str]) -> dict[str, int]:
    base = tree(tmp_path, files)
    return scanner.census(base / "src" / "decoy", base)


def refused_files(tmp_path: Path, files: dict[str, str]) -> str:
    with pytest.raises(scanner.HardFailure) as caught:
        scan_files(tmp_path, files)
    return str(caught.value)


@pytest.mark.parametrize("name", ["fallback_text", "legacy_text"])
def test_f7_a_mint_re_exported_through_another_module_is_refused(tmp_path: Path, name: str) -> None:
    files = {
        "a.py": f"from decoy._safe_messages import {name}\n\nX = 1\n",
        "b.py": f"from decoy.a import {name}\n\nY = {name}('x')\n",
    }
    assert "src/decoy/b.py" in refused_files(tmp_path, files)


@pytest.mark.parametrize("name", ["FallbackText", "LegacyText"])
def test_f7_a_marker_class_re_exported_through_another_module_is_refused(
    tmp_path: Path, name: str
) -> None:
    files = {
        "a.py": f"from decoy._safe_messages import {name}\n\nX = 1\n",
        "b.py": f"from decoy.a import {name}\n\ndef f(v: {name}) -> {name}:\n    return v\n",
    }
    assert "src/decoy/b.py" in refused_files(tmp_path, files)


@pytest.mark.parametrize(
    "body",
    [
        "def f(name):\n    return fallback_text(name)\n",
        "def f(name):\n    return fallback_text(f'a {name}')\n",
        "def f(b):\n    return fallback_text('a' + b)\n",
        "def f():\n    return fallback_text(text='x')\n",
        "def f(a):\n    return fallback_text(*a)\n",
        "def f():\n    return fallback_text('a', 'b')\n",
        "def f(c):\n    return fallback_text('a' if c else 'b')\n",
        "def f():\n    return fallback_text(b'x')\n",
        "ft = fallback_text\n",
        "import functools\nP = functools.partial(fallback_text, 'x')\n",
        "def f(m):\n    return getattr(m, 'fallback_text')('x')\n",
        "class Sub(FallbackText):\n    pass\n",
        "def f():\n    return FallbackText('x', _KEY)\n",
        "def f(v):\n    return str.__new__(FallbackText, v)\n",
        "from typing import cast\ndef f(v):\n    return cast(FallbackText, v)\n",
        "from decoy._safe_messages import fallback_text as ft\n",
        "import decoy._safe_messages as sm\nmake = sm.fallback_text\n",
    ],
)
def test_f7_each_fallback_hard_failure_shape_fails(tmp_path: Path, body: str) -> None:
    text = refused_files(tmp_path, {"m.py": FIXED_IMPORT + body})
    assert "src/decoy/m.py" in text and "'x'" not in text


@pytest.mark.parametrize(
    "call",
    [
        "acc.add_fail('n', 'plain')",
        "acc.add_warn('n', f'plain {x}')",
        "acc.add_pass(name='n', message='plain')",
    ],
)
def test_a_string_literal_passed_to_a_preflight_check_is_rejected(
    tmp_path: Path, call: str
) -> None:
    body = f"def f(acc, x):\n    {call}\n"
    assert "a string literal passed to a preflight check" in refused(tmp_path, body)


def test_a_typed_value_passed_to_a_preflight_check_is_not_rejected(tmp_path: Path) -> None:
    body = "def f(acc, text):\n    acc.add_fail('n', text)\n    acc.add_pass('n', make())\n"
    assert mine(keys(tmp_path, body)) == []


def test_f7_a_literal_call_and_an_annotation_pass_and_are_not_counted(tmp_path: Path) -> None:
    body = (
        "A = fallback_text('a')\n"
        "class C:\n    B: FallbackText = fallback_text('b' 'c')\n"
        "def f(v: FallbackText) -> FallbackText | None:\n    return fallback_text('d')\n"
    )
    assert mine(scan_files(tmp_path, {"m.py": FIXED_IMPORT + body})) == []


def test_f7_the_marker_module_accepts_only_its_own_fallback_forms(tmp_path: Path) -> None:
    sibling = REAL_SAFE + "\n\ndef sneaky(value):\n    return FallbackText(value, _KEY)\n"
    with pytest.raises(scanner.HardFailure) as caught:
        base = tree(tmp_path / "a", {}, sibling)
        scanner.census(base / "src" / "decoy", base)
    assert "_safe_messages.py::sneaky" in str(caught.value)
    reduce = REAL_SAFE + "\n\ndef again(self):\n    return (fallback_text, (str(self),))\n"
    with pytest.raises(scanner.HardFailure) as again:
        base = tree(tmp_path / "b", {}, reduce)
        scanner.census(base / "src" / "decoy", base)
    assert "_safe_messages.py::again" in str(again.value)


# ---- R16: table B, the boundaries where each sink checks ---------------------------------------


def test_r16_every_sink_param_reaches_its_check() -> None:
    assert scanner.table_b_problems(scanner.load()) == []


def _mutated(path: str, old: str, new: str) -> dict[str, ast.Module]:
    trees = scanner.load()
    text = (scanner.ROOT / path).read_text(encoding="utf-8")
    assert old in text, "the mutation must change the source"
    trees[path] = ast.parse(text.replace(old, new, 1))
    return trees


def test_r16_removing_the_bridge_call_in_the_preflight_helper_fails_the_table() -> None:
    trees = _mutated(
        "src/decoy/cli/preflight/_result.py",
        'return checked(message, site="preflight.check_result")',
        "return message",
    )
    problems = scanner.table_b_problems(trees)
    assert any("_checked: message does not reach check" in p for p in problems)
    assert not any("_CheckResult.__post_init__" in p for p in problems), (
        "the constructor edge holds"
    )


def test_r16_removing_the_emit_error_hint_check_fails_the_table() -> None:
    trees = _mutated(
        "src/decoy/ui/output.py",
        'advice = None if hint is None else render(checked_for_sink(hint, site="ui.emit_error"))',
        "advice = None",
    )
    assert any("emit_error: hint does not reach" in p for p in scanner.table_b_problems(trees))


def test_r16_an_unrelated_checked_method_is_not_the_checker() -> None:
    trees = _mutated(
        "src/decoy/cli/preflight/_result.py",
        'return checked(message, site="preflight.check_result")',
        "return other.checked(message)",
    )
    assert any(
        "_checked: message does not reach check" in p for p in scanner.table_b_problems(trees)
    )


def test_r16_a_delegate_called_on_another_object_is_not_the_delegate() -> None:
    trees = _mutated(
        "src/decoy/cli/run/_result.py",
        "    report_error(ctx, document, text, **kwargs)",
        "    other.report_error(ctx, document, text, **kwargs)",
    )
    problems = scanner.table_b_problems(trees)
    assert any("finish_error" in p and "does not reach report_error" in p for p in problems)


def test_r16_the_crash_document_forwards_the_checked_text() -> None:
    trees = _mutated(
        "src/decoy/ui/output.py",
        "emit_error(_JsonOnly(), command, shown, code=code)",
        "emit_error(_JsonOnly(), command, message, code=code)",
    )
    assert any(
        "emit_crash_document: shown does not reach emit_error" in p
        for p in scanner.table_b_problems(trees)
    )


def test_r16_a_problem_checks_its_text() -> None:
    trees = _mutated(
        "src/decoy/cli/lang/_shared.py",
        'checked_for_sink(self.text, site="cli.lang.Problem")',
        "self.text",
    )
    assert any(
        "Problem.__post_init__: self.text does not reach check" in p
        for p in scanner.table_b_problems(trees)
    )
