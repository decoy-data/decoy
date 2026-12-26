"""A stdout that is closed or full: one fixed message, exit 3, and the outputs stay whole.

These run the real process entry point, because the rule lives there and `CliRunner` swaps
stdout out.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.child_env import child_env
from tests.e2e.delivery_sink._support import latest, project

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX pipes and /dev/full")
full_disk = pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")

LOST = "error: could not write to standard output"
COMPLETE = "the run's output files are complete"
COMMANDS = {
    "explain": ["explain", "exit-codes"],
    "explain_json": ["explain", "exit-codes", "--json"],
    "schema": ["schema"],
    "help": ["--help"],
    "version": ["--version"],
    "templates": ["list", "templates"],
}


def _decoy(args: list[str], stdout, **kwargs) -> subprocess.CompletedProcess:
    env = child_env()
    env["DECOY_DEBUG"] = "0"
    return subprocess.run(
        [sys.executable, "-c", "from decoy.__main__ import app\napp()", *args],
        stdout=stdout,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
        **kwargs,
    )


def _closed_reader(args: list[str]) -> subprocess.CompletedProcess:
    """A pipe whose reader has already gone, so the first write fails every time."""
    read, write = os.pipe()
    os.close(read)
    try:
        return _decoy(args, write)
    finally:
        os.close(write)


def _full_device(args: list[str]) -> subprocess.CompletedProcess:
    with Path("/dev/full").open("w") as full:
        return _decoy(args, full)


def _closed_descriptor(args: list[str]) -> subprocess.CompletedProcess:
    return _decoy(args, None, preexec_fn=lambda: os.close(1))


def _assert_lost(done: subprocess.CompletedProcess) -> None:
    assert done.returncode == 3, done.stderr
    assert done.stderr.count(LOST) == 1, done.stderr
    assert "internal error" not in done.stderr
    assert "Traceback" not in done.stderr and "Exception ignored" not in done.stderr


@pytest.mark.parametrize("name", COMMANDS)
def test_a_reader_that_is_gone_exits_3(name: str) -> None:
    _assert_lost(_closed_reader(COMMANDS[name]))


@full_disk
@pytest.mark.parametrize("name", COMMANDS)
def test_a_full_device_exits_3(name: str) -> None:
    _assert_lost(_full_device(COMMANDS[name]))


@pytest.mark.parametrize("name", ["explain_json", "schema", "templates"])
def test_a_closed_descriptor_exits_3(name: str) -> None:
    _assert_lost(_closed_descriptor(COMMANDS[name]))


@pytest.mark.parametrize("name", COMMANDS)
def test_a_reader_that_takes_everything_still_exits_0(name: str) -> None:
    done = _decoy(COMMANDS[name], subprocess.PIPE)
    assert done.returncode == 0, done.stderr
    assert done.stdout and LOST not in done.stderr


@full_disk
def test_quiet_writes_nothing_so_a_full_device_changes_nothing() -> None:
    done = _full_device(["schema", "--quiet"])
    assert done.returncode == 0, done.stderr
    assert LOST not in done.stderr


@pytest.mark.parametrize("flags", [["--json"], [], ["--json", "--chunked"]])
def test_a_run_with_a_lost_stdout_still_delivers_and_says_so(
    tmp_path: Path, flags: list[str]
) -> None:
    root, yml = project(tmp_path)
    done = _closed_reader(["run", str(yml), "--no-native", *flags])
    _assert_lost(done)
    assert COMPLETE in done.stderr
    run_id = latest(root)
    assert run_id is not None
    assert (root / "out" / "orders" / run_id / "t1.csv").read_text().count("\n") == 3


def test_a_refused_run_does_not_claim_complete_outputs(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    (yml.parents[2] / "in1.csv").unlink()
    done = _closed_reader(["run", str(yml), "--no-native", "--json"])
    _assert_lost(done)
    assert COMPLETE not in done.stderr


@full_disk
@pytest.mark.parametrize("command", ["validate", "list"])
def test_project_commands_on_a_full_device(tmp_path: Path, command: str) -> None:
    _root, yml = project(tmp_path)
    args = (
        ["validate", str(yml)]
        if command == "validate"
        else ["--project", str(_root), "project", "list"]
    )
    _assert_lost(_full_device(args))


@full_disk
@pytest.mark.parametrize("name", ["explain", "help", "version", "templates"])
def test_an_ascii_stdout_on_a_full_device_exits_3(name: str, monkeypatch) -> None:
    # Click then writes through the binary buffer under the text stream.
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    monkeypatch.setenv("PYTHONUNBUFFERED", "1")
    _assert_lost(_full_device(COMMANDS[name]))
    assert _decoy(COMMANDS[name], subprocess.PIPE).returncode == 0


def test_run_all_with_every_pipeline_delivered_says_the_files_are_complete(tmp_path: Path) -> None:
    root, _yml = project(tmp_path)
    done = _closed_reader(["--project", str(root), "run", "--all", "--no-native", "--json"])
    _assert_lost(done)
    assert COMPLETE in done.stderr


@pytest.mark.parametrize("flags", [["--rows", "1"], ["--all", "--rows", "1"]])
def test_a_preview_never_claims_complete_outputs(tmp_path: Path, flags: list[str]) -> None:
    root, yml = project(tmp_path)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "tables": [
            {
                "name": "t",
                "row_count": 3,
                "generate_columns": [{"name": "id", "type": "sequence", "start": 1, "step": 1}],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    args = ["--project", str(root), "run", "--no-native", "--json", *flags]
    seen = _decoy(args, subprocess.PIPE)
    assert seen.returncode == 0, seen.stdout + seen.stderr  # the preview itself works
    done = _closed_reader(args)
    _assert_lost(done)
    assert COMPLETE not in done.stderr
    assert latest(root) is None


@pytest.mark.skipif(not hasattr(os, "pipe2"), reason="needs a non-blocking pipe")
def test_a_binary_write_that_takes_nothing_is_a_loss(monkeypatch) -> None:
    import fcntl

    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    monkeypatch.setenv("PYTHONUNBUFFERED", "1")
    read, write = os.pipe2(os.O_NONBLOCK)
    try:
        os.write(write, b"x" * fcntl.fcntl(write, fcntl.F_GETPIPE_SZ))
        _assert_lost(_decoy(["--version"], write))
    finally:
        os.close(read)
        os.close(write)
