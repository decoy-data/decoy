"""One owner for the engine's two reasons that mean `allow_real_categories: true` is missing.

The gate's fix text and the scaffold's list of columns both ask `consent_codes()`. If the engine
adds a third reason of that family, the first test turns red until the owner lists it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy.cli.gate import consent_codes
from decoy.cli.gate._plan_text import _fix

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy" / "cli"


def test_the_owner_lists_the_whole_engine_family() -> None:
    from decoy_engine import reasons

    family = {
        str(getattr(reasons.plan, name))
        for name in dir(reasons.plan)
        if name.startswith("STATISTICAL_REAL_") and name.endswith("_NOT_ALLOWED")
    }
    assert family == set(consent_codes()) and len(family) == 2


@pytest.mark.parametrize("code", consent_codes())
def test_the_gate_gives_the_same_fix_for_each_reason(code: str) -> None:
    fix = _fix(code)
    assert fix is not None and "allow_real_categories: true" in str(
        fix.text if hasattr(fix, "text") else fix
    )


def test_fit_and_scaffold_ask_the_same_function_for_the_consent_columns() -> None:
    assert "consent_columns(" in (SRC / "fit/_kept.py").read_text(encoding="utf-8")
    assert "consent_columns(" in (SRC / "gen/_scaffold.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["gate/_plan_text.py", "gen/_scaffold.py", "fit/_kept.py"])
def test_no_consumer_keeps_its_own_list_of_the_reasons(path: str) -> None:
    text = (SRC / path).read_text(encoding="utf-8")
    assert "STATISTICAL_REAL_" not in text
    assert "consent_codes" in text or "consent_columns" in text
