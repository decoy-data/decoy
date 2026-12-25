"""`out/` and `out/<pipeline>/` are created owner-only; a folder that exists keeps its mode.

Mutation: creating either with the default mode turns the first test red; a chmod of an existing
folder turns the second red.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from decoy.cli.io._layout import name_dir, prepare_out

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture(autouse=True)
def _common_umask():
    previous = os.umask(0o022)
    yield
    os.umask(previous)


def test_new_output_folders_are_owner_only(tmp_path: Path) -> None:
    out, _ = prepare_out(tmp_path)
    folder = name_dir(out, "mask")

    assert (_mode(out), _mode(folder)) == (0o700, 0o700)


def test_existing_output_folders_keep_their_mode(tmp_path: Path) -> None:
    (tmp_path / "out" / "mask").mkdir(parents=True)
    os.chmod(tmp_path / "out", 0o775)
    os.chmod(tmp_path / "out" / "mask", 0o750)

    out, _ = prepare_out(tmp_path)
    folder = name_dir(out, "mask")

    assert (_mode(out), _mode(folder)) == (0o775, 0o750)
