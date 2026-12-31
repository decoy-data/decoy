"""A vault or evidence file that cannot be written is a write refusal, not "another run"."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from decoy.cli.run._context import DELIVERY_SIDE_FILE_BUSY
from tests.e2e.delivery_sink._support import document, latest, project, run, vaulted

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")
_WRITE_FAILED = "atomic_write_failed"


def _envelope(result) -> dict:
    return json.loads(result.output[result.output.index("{") :])


def _assert_write_refusal(result, root: Path, reason: str) -> None:
    assert result.exit_code == 3, result.output
    body = _envelope(result)
    assert body["code"] == _WRITE_FAILED
    assert reason in body["error"]
    assert DELIVERY_SIDE_FILE_BUSY not in result.output
    assert "another run" not in result.output
    assert latest(root) is None


@posix
@pytest.mark.parametrize("flag", ["--evidence-out", "--vault"])
def test_a_side_file_under_a_regular_file_is_a_write_refusal(
    tmp_path: Path, monkeypatch, flag: str
) -> None:
    root, yml = project(tmp_path, tables=1)
    vaulted(yml, monkeypatch)
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    args = [flag, str(blocker / "side.out")]
    if flag == "--evidence-out":
        args += ["--vault", str(tmp_path / "v.db")]
    _assert_write_refusal(run(yml, *args), root, "Not a directory")


@posix
@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root ignores folder modes")
def test_a_side_file_in_a_read_only_folder_is_a_write_refusal(tmp_path: Path) -> None:
    root, yml = project(tmp_path, tables=1)
    folder = tmp_path / "ro"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        result = run(yml, "--evidence-out", str(folder / "e.json"))
    finally:
        folder.chmod(0o700)
    _assert_write_refusal(result, root, "Permission denied")


@posix
def test_the_result_document_names_the_write_failure(tmp_path: Path, monkeypatch) -> None:
    _, yml = project(tmp_path, tables=1)
    vaulted(yml, monkeypatch)
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")

    result = run(yml, "--evidence-out", str(blocker / "e.json"), "--vault", str(tmp_path / "v.db"))

    reason = document(result)["failure"]["reason"]
    assert (reason["namespace"], reason["code"]) == ("decoy", _WRITE_FAILED)
