"""The engine's reasons for a generated column that puts real source values out without consent.

One owner for the pair: the refusal's fix text (`_plan_text`) and the scaffold's list of columns
that need `allow_real_categories: true` (`gen._scaffold`) both ask here. The engine decides which
column needs consent; this module only names the reasons it answers with.
"""

from __future__ import annotations

from collections.abc import Sequence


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


def consent_columns(snapshot: dict, names: Sequence[str]) -> list[str]:
    """The `names` of a snapshot that need `allow_real_categories: true` to be generated, in the
    given order. The engine decides, column by column (`load_spec`, the check the run makes); this
    only keeps the columns it refuses with one of `consent_codes()`."""
    from decoy_engine.generation.statistical import StatisticalSpecError, load_spec

    needing = []
    for name in names:
        try:
            load_spec({"name": name, "type": "statistical"}, snapshot=snapshot)
        except StatisticalSpecError as refusal:
            if str(refusal.code) in consent_codes():
                needing.append(name)
    return needing
