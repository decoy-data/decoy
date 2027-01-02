"""The engine's reasons for a generated column that puts real source values out without consent.

One owner for the pair: the refusal's fix text (`_plan_text`) and the scaffold's list of columns
that need `allow_real_categories: true` (`gen._scaffold`) both ask here. The engine decides which
column needs consent; this module only names the reasons it answers with.
"""

from __future__ import annotations


def consent_codes() -> tuple[str, ...]:
    """The plan reasons that mean `allow_real_categories: true` is missing on a column."""
    from decoy_engine.reasons.plan import (
        STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED,
        STATISTICAL_REAL_NUMBERS_NOT_ALLOWED,
    )

    return (
        str(STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED),
        str(STATISTICAL_REAL_NUMBERS_NOT_ALLOWED),
    )
