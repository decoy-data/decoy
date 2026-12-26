"""AT-UK1-19 (wheel half): the built wheel carries both pinned key files.

A pin that is missing from the wheel is a runtime that cannot rotate: `release_key` would raise
on the first read. This builds the real wheel with the project's build backend.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

hatchling = pytest.importorskip("hatchling.builders.wheel")

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_the_built_wheel_lists_both_pins_and_the_rotation_modules(tmp_path: Path) -> None:
    builder = hatchling.WheelBuilder(str(REPO_ROOT))
    built = list(builder.build(directory=str(tmp_path), versions=["standard"]))

    assert len(built) == 1
    with zipfile.ZipFile(built[0]) as wheel:
        names = set(wheel.namelist())
    for name in (
        "release_key.pub.pem",
        "release_backup_key.pub.pem",
        "key_rotation.py",
        "trust_state.py",
        "errors.py",
        "first_install.py",
    ):
        assert f"decoy/distribution/{name}" in names
