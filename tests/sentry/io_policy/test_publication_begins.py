"""Every call that can put an output of a run in place says when it is about to.

A vault is removed after a failed publication only when nothing had begun to be replaced, so a
publishing call that does not pass `placing` would let a needed vault be removed.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"
PUBLISHERS = {"publish_staged", "publish_one"}
# The one function that replaces the files of a batch, and calls `placing` first.
CHOKE_POINT = "_atomic_batch.py"


def _calls(source: str) -> list[tuple[str, bool]]:
    """(name, passes `placing`) for each call of a publisher."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue  # the sink's own `publish_staged` is a method, not the batch's function
        name = node.func.id
        if name in PUBLISHERS:
            found.append((name, any(k.arg == "placing" for k in node.keywords)))
    return found


def test_every_publishing_call_passes_placing() -> None:
    seen, missing = [], []
    for path in sorted(SRC.rglob("*.py")):
        for name, passes in _calls(path.read_text(encoding="utf-8")):
            where = f"{path.relative_to(SRC).as_posix()}: {name}"
            seen.append(where)
            if not passes:
                missing.append(where)
    assert missing == []
    assert len(seen) >= 4, seen  # the batch, the table, the quarantine and the wrapper


def test_a_call_without_placing_is_caught() -> None:
    assert _calls("publish_one(target, outcome)") == [("publish_one", False)]
    assert _calls("publish_staged(t, journal=None, placing=p)") == [("publish_staged", True)]


def test_the_batch_says_so_before_it_replaces_anything() -> None:
    source = (SRC / CHOKE_POINT).read_text(encoding="utf-8")
    assert source.index("placing()") < source.index("for mode, entry, record in zip(")
