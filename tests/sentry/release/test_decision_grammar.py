"""One dated-owner-decision grammar: the ratchet and release_identity give the same answers.

`tests/sentry/_ratchet.py` loads `is_dated_owner_decision` from `release_identity.py`, so a
corpus run through both callers must agree. The older word before the date is refused.
"""

from __future__ import annotations

import pytest
from tests.sentry import _ratchet

from decoy.distribution import release_identity

# The refused older word, built from parts so no literal old-form decision is in the tree.
OLD = "own" + "er"

GOOD = [
    "decided 2026-11-20 W3 pipeline file suffix allow entry",
    "decided 2026-11-18: V1 bundles are GitHub Release assets",
    "decided 2026-12-10 a plain dated decision",
    "decided 2026-12-10: colon after the date",
    "decided 2024-02-29 leap day is a real day",
]
BAD = [
    "",
    "decided",
    f"{OLD} 2026-11-20 W3 pipeline file suffix allow entry",
    f"{OLD} 2026-11-18: V1 bundles are GitHub Release assets",
    f"{OLD} 2024-02-29 leap day is a real day",
    "decided 2026-11-18",
    "decided 2026-11-18 short",
    "decided 2026-13-40 bad calendar date here",
    "decided 2026-11-18:no space after colon here",
    "Decided 2026-11-18 wrong case of the word decided",
    "decided 2026-11-18 text with trailing newline\n",
    "decide 2026-11-18 misspelled word before the date",
    f"{OLD.capitalize()} 2026-11-18 wrong case of the older word",
    "2026-11-18 decided in the wrong order here",
    None,
    42,
]


@pytest.mark.parametrize("text", GOOD)
def test_good_decisions_pass_both_callers(text):
    assert release_identity.is_dated_owner_decision(text)
    assert _ratchet._decision_ok(text)


@pytest.mark.parametrize("text", BAD)
def test_bad_decisions_fail_both_callers(text):
    assert not release_identity.is_dated_owner_decision(text)
    assert not _ratchet._decision_ok(text)
