"""The release tests read a copy of `licences.toml` that also lists the made-up dependencies of the
stages they build by hand (see `licences_with_fixture_dependencies`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from packaging_tools import stage_licences as sl
from tests.unit.release._stage_fixture import licences_with_fixture_dependencies


@pytest.fixture(scope="session")
def _fixture_licences(tmp_path_factory) -> Path:
    return licences_with_fixture_dependencies(tmp_path_factory.mktemp("licences"))


@pytest.fixture(autouse=True)
def _release_tests_read_the_augmented_licences(monkeypatch, _fixture_licences):
    monkeypatch.setattr(sl, "LICENCES_TOML", _fixture_licences)
