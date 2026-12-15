"""The CLI keeps no copy of the engine's native-route rules (ROUTE-LABEL-TRUTH 2-cli-a).

The engine decides what runs native. A CLI-side copy went stale and refused valid jobs, so the
names below must not come back in `src/`.
"""

from __future__ import annotations

from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"

_DELETED = (
    "static_native_eligibility",
    "_NATIVE_STRATEGIES",
    "_COMPANION_DEPENDENT_STRATEGIES",
    "_NATIVE_SOURCE_FORMATS",
    "_has_when_gate",
    "native.eligibility",
)


def test_deleted_native_rule_copies_stay_deleted() -> None:
    hits = [
        f"{path.relative_to(_SRC)}: {name}"
        for path in sorted(_SRC.rglob("*.py"))
        for text in (path.read_text(encoding="utf-8"),)
        for name in _DELETED
        if name in text
    ]
    assert hits == []
