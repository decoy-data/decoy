"""AT-31 (reader half): `scripts/qa/checklist.py` is the one reader of the checklist's groups."""

from __future__ import annotations

import pytest
from scripts.qa import checklist

TEXT = """\
## Groups

| # | Group | Ids | Roadmap group | Waits on rows |
|---|---|---|---|---|
| 1 | [Alpha](#1-alpha) | AA-01 to AA-02 | run | 1 |
| 2 | [Beta](#2-beta) | BB-01 to BB-01 | scan | 2 |

## 1. Alpha

| Id | Command | Exit | Expected | Rows | Pass/fail |
|---|---|---|---|---|---|
| AA-01 | `decoy a` | 0 | ok | 1 |  |
| AA-02 | `decoy b` | 0 | ok | 1 |  |

## 2. Beta

| Id | Command | Exit | Expected | Rows | Pass/fail |
|---|---|---|---|---|---|
| BB-01 | `decoy c` | 0 | ok | 2 |  |
"""


def test_the_real_checklist_groups_check_ids_and_roadmap_keys() -> None:
    assert checklist.checks_of("LIB")[0] == "LIB-01" and len(checklist.checks_of("LIB")) == 10
    assert checklist.group_of("LIB-04") == "LIB"
    assert checklist.roadmap_of("LIB") == "library"
    assert "LIB" in checklist.prefixes() and len(checklist.prefixes()) == 16
    with pytest.raises(KeyError):
        checklist.group_of("LIB-99")


def test_a_small_checklist_parses_to_groups_and_ids() -> None:
    parsed = checklist.load(TEXT)
    assert parsed.ids == {"AA": ("AA-01", "AA-02"), "BB": ("BB-01",)}
    assert parsed.groups["BB"].roadmap == "scan"


def test_a_check_in_a_group_that_does_not_own_its_id_is_refused() -> None:
    with pytest.raises(ValueError, match="does not own"):
        checklist.load(TEXT.replace("| BB-01 |", "| AA-09 |"))


def test_two_groups_with_one_prefix_are_refused() -> None:
    with pytest.raises(ValueError, match="share an id prefix"):
        checklist.load(TEXT.replace("BB-01 to BB-01", "AA-03 to AA-04"))
