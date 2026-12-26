"""A bad `demo --out-dir` or `schema --output` is a refusal with a reason, never a crash."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


def _refusal(exit_code: int, *args: str) -> dict:
    result = runner.invoke(app, [*args, "--json"])
    assert result.exit_code == exit_code, (result.output, result.exception)
    body = json.loads(result.output[result.output.index("{") :])
    assert body["status"] == "error"
    assert "internal error" not in body["error"]
    return body


@pytest.fixture
def blocker(tmp_path: Path) -> Path:
    path = tmp_path / "blocker"
    path.write_text("keep", encoding="utf-8")
    return path


@pytest.mark.parametrize("below", [(), ("sub",), ("sub", "deeper")])
def test_demo_out_dir_at_or_under_a_file_exits_1(blocker: Path, below: tuple[str, ...]) -> None:
    body = _refusal(1, "demo", "--out-dir", str(blocker.joinpath(*below)))
    assert body["code"] == "layout.input_wrong_kind"
    assert blocker.read_text(encoding="utf-8") == "keep"


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root ignores folder modes")
def test_demo_out_dir_that_cannot_be_made_exits_3(tmp_path: Path) -> None:
    folder = tmp_path / "ro"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        body = _refusal(3, "demo", "--out-dir", str(folder / "demo"))
    finally:
        folder.chmod(0o700)
    assert "Permission denied" in body["error"]


def test_schema_output_into_a_missing_folder_exits_1(tmp_path: Path) -> None:
    body = _refusal(1, "schema", "--output", str(tmp_path / "nodir" / "s.json"))
    assert body["code"] == "layout.input_missing"
    assert not (tmp_path / "nodir").exists()


def test_schema_output_under_a_file_exits_1(blocker: Path) -> None:
    _refusal(1, "schema", "--output", str(blocker / "s.json"))
    assert blocker.read_text(encoding="utf-8") == "keep"


def test_schema_output_naming_a_folder_exits_1(tmp_path: Path) -> None:
    assert _refusal(1, "schema", "--output", str(tmp_path))["code"] == "layout.input_wrong_kind"


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root ignores folder modes")
def test_schema_output_that_cannot_be_written_exits_3(tmp_path: Path) -> None:
    folder = tmp_path / "ro"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        body = _refusal(3, "schema", "--output", str(folder / "s.json"))
    finally:
        folder.chmod(0o700)
    assert "Permission denied" in body["error"]


def test_schema_output_still_writes_the_schema(tmp_path: Path) -> None:
    target = tmp_path / "s.json"
    result = runner.invoke(app, ["schema", "--output", str(target)])
    assert result.exit_code == 0, result.output
    assert "properties" in json.loads(target.read_text(encoding="utf-8"))


def test_a_schema_replaced_but_not_synced_does_not_claim_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy import _atomic

    target = tmp_path / "s.json"
    target.write_text("old", encoding="utf-8")

    def cannot_sync(*_args: object) -> None:
        raise _atomic.AtomicWriteError(_atomic.ATOMIC_SYNC_FAILED, 5)

    monkeypatch.setattr(_atomic, "_sync_directories", cannot_sync)
    body = _refusal(3, "schema", "--output", str(target))
    assert target.read_text(encoding="utf-8") != "old"
    assert "not written" not in body["error"]
    assert "kept" not in body.get("hint", "")
    assert "atomic_sync_failed" in body["error"]
