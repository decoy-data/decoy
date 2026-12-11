"""V11: the reader of the engine's validation block refuses a bad shape and tolerates extras."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from decoy.ui import checks as _validation

RESULT: dict[str, Any] = {
    "validator": "luhn",
    "entry_index": 0,
    "status": "passed",
    "checked": (("customers", "cc"),),
    "skipped": (),
    "failing_row_count": 0,
}


def _metrics(**changes: object) -> dict[str, Any]:
    result = {**copy.deepcopy(RESULT), **changes}
    return {"validation": {"validators": {"passed": True, "findings": (), "results": (result,)}}}


def test_a_well_formed_block_is_read() -> None:
    member = _validation.member(_metrics())
    assert member is not None
    assert member["passed"] is True
    assert member["results"][0]["checked"] == [{"table": "customers", "column": "cc"}]


@pytest.mark.parametrize("bad", [True, "3", 3.0, -1])
def test_a_failing_row_count_that_is_not_a_count_is_refused(bad: object) -> None:
    assert _validation.member(_metrics(failing_row_count=bad)) is None


def test_a_free_text_status_is_refused() -> None:
    assert _validation.member(_metrics(status="all good")) is None


def test_an_unknown_extra_field_is_tolerated_and_dropped() -> None:
    member = _validation.member(_metrics(extra_field="x"))
    assert member is not None
    assert "extra_field" not in member["results"][0]


def test_no_block_gives_no_member() -> None:
    assert _validation.member({}) is None
    assert _validation.member({"validation": {"validators": {"results": ()}}}) is None
