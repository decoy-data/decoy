"""AT-H0: the fake host passes the adapter contract, and `missing_names` compares two listings."""

from __future__ import annotations

import pytest
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._fake_host import FakeHost
from tests.unit.release.pipeline._host_contract import HostContract


class TestFakeHost(HostContract):
    @pytest.fixture
    def adapter(self) -> FakeHost:
        return FakeHost()


WANTED = {"b": "2", "a": "1", "c": "3"}


@pytest.mark.parametrize(
    ("listed", "missing"),
    [({}, ["a", "b", "c"]), ({"b": "2"}, ["a", "c"]), (dict(WANTED), [])],
    ids=["empty", "partial", "complete"],
)
def test_missing_names_are_those_still_to_upload(listed, missing) -> None:
    assert load_rel("_rel_host").missing_names(listed, WANTED) == missing


@pytest.mark.parametrize(
    "listed",
    [{"d": "4"}, {"A": "1"}, {"a": "9"}, {"a": "1", "b": "2", "c": "3", "d": "4"}],
    ids=["extra", "other-case", "other-bytes", "superset"],
)
def test_an_extra_name_or_other_bytes_is_a_conflict(listed) -> None:
    with pytest.raises(StepFailed) as caught:
        load_rel("_rel_host").missing_names(listed, WANTED)
    assert caught.value.args == ("publish_release_conflict",)
