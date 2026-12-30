"""Fixtures of the stop-signal tests."""

from __future__ import annotations

import sys

import pytest

from tests.e2e.stop_signals._harness import Cli, Project

if sys.platform == "win32":  # POSIX signals
    collect_ignore_glob = ["test_*.py"]


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path / "project")


@pytest.fixture
def cli(project):
    """Start a held CLI process; every one is gone when the test ends."""
    started: list[Cli] = []

    def start(*args, **kwargs) -> Cli:
        started.append(Cli(kwargs.pop("project", project), *args, **kwargs))
        return started[-1]

    yield start
    for process in started:
        process.close()
