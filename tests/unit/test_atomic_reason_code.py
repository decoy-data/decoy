"""`decoy._atomic` loads without the engine, so it holds the code the engine registers as its own
text. This keeps the two the same."""

from __future__ import annotations

from decoy_engine import reasons

from decoy import _atomic


def test_the_writers_code_is_the_engines() -> None:
    assert _atomic.ATOMIC_WRITE_FAILED == str(reasons.decoy.ATOMIC_WRITE_FAILED)
