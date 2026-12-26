"""The release tests read a copy of `licences.toml` that also lists the made-up dependencies of the
stages they build by hand (see `licences_with_fixture_dependencies`), and a copy of the release
inputs whose `first_release` is always 1.0.0."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from packaging_tools import channel_document
from packaging_tools import stage_licences as sl
from tests.unit.release._stage_fixture import licences_with_fixture_dependencies


@pytest.fixture(scope="session")
def _fixture_licences(tmp_path_factory) -> Path:
    return licences_with_fixture_dependencies(tmp_path_factory.mktemp("licences"))


@pytest.fixture(autouse=True)
def _release_tests_read_the_augmented_licences(monkeypatch, _fixture_licences):
    monkeypatch.setattr(sl, "LICENCES_TOML", _fixture_licences)


def release_inputs_naming(first_release: str, path: Path) -> Path:
    """The committed release inputs, with ``first_release`` as given, written to ``path``."""
    text = channel_document.RELEASE_INPUTS.read_text(encoding="utf-8")
    line = f'first_release = "{first_release}"'
    changed, count = re.subn(r'^first_release = "[^"]*"$', line, text, flags=re.M)
    assert count == 1
    path.write_text(changed, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _release_tests_start_at_1_0_0(monkeypatch, tmp_path_factory):
    """A replacement first release changes the committed value (docs/release/runbook.md), and the
    tests must stay green in that commit. The version is an example;
    `test_first_release_line.py` reads the committed value."""
    path = tmp_path_factory.mktemp("inputs") / "release_inputs.toml"
    monkeypatch.setattr(channel_document, "RELEASE_INPUTS", release_inputs_naming("1.0.0", path))
