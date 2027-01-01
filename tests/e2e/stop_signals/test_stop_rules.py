"""Ignored signals, a second signal, child processes, SIGKILL and library use."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator

import pytest

from decoy.ci._git import GitBudget, run_git
from tests.e2e.stop_signals._harness import (
    CLEANUP,
    SNAPSHOT,
    WRITTEN,
    Cli,
    Project,
)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_an_ignored_signal_stays_ignored(project, cli, signum) -> None:
    running = cli(["run", "p"], [WRITTEN], ignore=[signum])
    running.held("written")

    running.signal(signum)
    running.let_go()

    assert running.wait() == 0, running.err
    assert [name for name in project.files() if name.endswith("p.csv")]


def _held_in_clean_up(project, cli, first: int) -> Cli:
    """A run stopped by `first` that now waits while it removes its snapshot."""
    running = cli(["run", "p", "--duckdb-source", project.duckdb()], [SNAPSHOT, CLEANUP])
    running.held("snapshot")
    running.signal(first)
    running.held("cleanup")
    return running


@pytest.mark.parametrize("second", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_second_signal_does_not_cut_the_clean_up_short(project, cli, second) -> None:
    running = _held_in_clean_up(project, cli, signal.SIGTERM)

    running.signal(second)
    running.let_go()

    assert running.wait() == 143, running.err
    assert project.scratch() == []
    assert not running.left_running()


@pytest.mark.parametrize(
    ("first", "code"), [(signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGINT, 130)]
)
def test_two_more_ctrl_c_end_the_program_at_once(project, cli, first, code) -> None:
    running = _held_in_clean_up(project, cli, first)

    running.signal(signal.SIGINT)
    running.signal(signal.SIGTERM)  # absorbed: only Ctrl-C can force the end
    with pytest.raises(subprocess.TimeoutExpired):
        running.proc.wait(timeout=1)
    running.signal(signal.SIGINT)

    assert running.wait() == code  # without the release: the clean-up is not waited for


@pytest.mark.parametrize("group", [False, True], ids=["parent-only", "process-group"])
@pytest.mark.parametrize(
    ("signum", "code"), [(signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGINT, 130)]
)
def test_run_all_ends_its_child_and_waits_for_its_clean_up(
    project, cli, group, signum, code
) -> None:
    project.pipeline("q")
    running = cli(["run", "--all"], in_children=[WRITTEN])
    child = running.held("written")
    assert child != running.proc.pid

    (running.signal_group if group else running.signal)(signum)

    assert running.wait() == code, running.err
    assert not running.left_running()
    assert project.files() == []
    assert project.scratch() == []


def test_doctor_and_the_next_run_count_what_sigkill_left(project, cli) -> None:
    running = cli(["run", "p", "--duckdb-source", project.duckdb()], [SNAPSHOT])
    running.held("snapshot")

    running.signal(signal.SIGKILL)
    running.wait()

    assert list(project.tmp.rglob("*.parquet"))
    doctor = cli(["doctor", "--json"])
    doctor.wait()
    [row] = [c for c in json.loads(doctor.out)["checks"] if c["name"] == "scratch"]
    assert row["note"].startswith("1 leftover scratch folder"), row
    again = cli(["run", "p"])
    assert again.wait() == 0, again.err
    assert "1 leftover scratch folder" in " ".join(again.err.split())


def test_a_live_snapshot_is_not_counted(project, cli, tmp_path) -> None:
    running = cli(["run", "p", "--duckdb-source", project.duckdb()], [SNAPSHOT])
    running.held("snapshot")
    other = Project(tmp_path / "other")
    other.env["TMPDIR"] = str(project.tmp)

    doctor = Cli(other, ["doctor", "--json"])
    try:
        doctor.wait()
    finally:
        doctor.close()

    [row] = [c for c in json.loads(doctor.out)["checks"] if c["name"] == "scratch"]
    assert row["note"] == "no leftover scratch"


def test_the_library_leaves_signal_handling_to_its_caller(project) -> None:
    code = (
        "import signal, sys, decoy.api, decoy.__main__\n"
        "before = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]\n"
        "decoy.api.mask(config='pipelines/p/pipeline.yaml', native=False)\n"
        "after = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]\n"
        "sys.exit(0 if before == after and after[1] is signal.SIG_DFL else 1)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=project.root,
        env=project.env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    ("signum", "code"),
    [(signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGINT, 130)],
    ids=["sigterm", "sighup", "ctrl-c"],
)
@pytest.mark.parametrize("fails", [False, True], ids=["after-success", "after-a-failure"])
def test_a_first_signal_during_the_clean_up_waits_for_it(project, cli, signum, code, fails) -> None:
    broken = [{"target": "decoy_engine:run_pipeline", "fail": True, "label": "-"}]
    holds = [CLEANUP, *(broken if fails else [])]  # a failing engine ends it by the error path
    running = cli(["run", "p", "--json", "--duckdb-source", project.duckdb()], holds)
    running.held("cleanup")

    running.signal(signum)
    running.let_go()

    assert running.wait() == code, running.err
    # A run that had delivered reports what it delivered; one that failed reports itself stopped.
    status = "cancelled" if fails else "succeeded"
    assert json.loads(running.out)["result"]["status"] == status, running.out
    assert project.scratch() == []
    assert not running.left_running()


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_the_first_interrupt_of_a_git_call_is_passed_on(tmp_path, monkeypatch, windows) -> None:
    fake = tmp_path / "git"
    fake.write_text("#!/bin/sh\nexec sleep 60\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    if windows:  # no process groups there
        monkeypatch.delattr(os, "killpg")
    first = KeyboardInterrupt()
    started: list[subprocess.Popen] = []
    real = subprocess.Popen.communicate

    def interrupted(self, *args, **kwargs):
        if not started:
            started.append(self)
            raise first
        real(self, *args, **kwargs)  # reaps, then a second interrupt arrives
        raise KeyboardInterrupt("second")

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)

    with pytest.raises(KeyboardInterrupt) as got:
        run_git(["version"], tmp_path, GitBudget(30))

    assert got.value is first
    assert started[0].poll() == -signal.SIGKILL


@pytest.mark.parametrize(
    ("signum", "code"),
    [(signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGINT, 130)],
    ids=["sigterm", "sighup", "ctrl-c"],
)
def test_the_exit_follows_the_first_signal_whatever_the_code_made_of_it(
    project, cli, signum, code
) -> None:
    """Code that takes the interrupt and goes on still cannot turn the exit into a success."""
    running = cli(["run", "p"], [{**WRITTEN, "swallow": "return"}])
    running.held("written")

    running.signal(signum)

    assert running.wait() == code, running.err


@contextlib.contextmanager
def _full_pipe() -> Iterator[int]:
    """The write end of a pipe that is full and that nobody reads."""
    reader, writer = os.pipe()
    os.set_blocking(writer, False)
    with contextlib.suppress(BlockingIOError):
        while True:
            os.write(writer, b"x" * 65536)
    os.set_blocking(writer, True)
    try:
        yield writer
    finally:
        os.close(reader)
        os.close(writer)


def _signal_until_it_ends(project, running) -> None:
    """Send SIGTERM again each time the clean-up is seen to be over, until the process ends."""
    deadline = time.monotonic() + 60
    while running.proc.poll() is None:
        assert time.monotonic() < deadline, "the process could not be ended"
        with contextlib.suppress(subprocess.TimeoutExpired):
            running.proc.wait(timeout=0.5)
        if running.proc.poll() is None and not project.scratch():
            running.signal(signal.SIGTERM)


@pytest.mark.serial  # it waits on the clock for a process that may never end
def test_a_report_nobody_reads_can_still_be_ended(project, cli) -> None:
    """The first signal cleans up. The second ends a process blocked on its report."""
    with _full_pipe() as writer:
        args = ["run", "p", "--json", "--duckdb-source", project.duckdb()]
        running = cli(args, [SNAPSHOT], stdout=writer)
        running.held("snapshot")
        running.signal(signal.SIGTERM)
        _signal_until_it_ends(project, running)

    assert running.proc.returncode == 128 + signal.SIGTERM  # the first signal's status
    assert project.scratch() == []


@pytest.mark.serial  # it waits on the clock for a process that may never end
def test_output_nobody_reads_can_still_be_ended(project, cli) -> None:
    """A stop with no report: the summary blocks, and what is left of it is flushed last."""
    with _full_pipe() as writer:
        args = ["run", "p", "--duckdb-source", project.duckdb()]
        running = cli(args, [SNAPSHOT], stdout=writer)
        running.held("snapshot")
        running.let_go()
        deadline = time.monotonic() + 60
        while project.scratch() or not project.files():
            assert time.monotonic() < deadline, "the run did not get to its summary"
            time.sleep(0.1)
        time.sleep(3)  # the summary is now blocked
        running.signal(signal.SIGTERM)
        time.sleep(1)
        _signal_until_it_ends(project, running)

    assert running.proc.returncode == 128 + signal.SIGTERM  # the first signal's status
    assert project.scratch() == []


@pytest.mark.parametrize("second", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_an_error_report_does_not_open_the_clean_up_to_a_second_signal(
    project, cli, second
) -> None:
    """The interrupt comes out as an ordinary error, which `tokenize` reports before it cleans
    up."""
    (project.root / "k.yaml").write_text(
        "version: 2\n"
        "global_settings: {mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources: {t: {type: file, format: csv, has_header: true, path: data.csv}}\n"
        "tables: [{name: t, columns: [{name: a, strategy: tokenize, namespace: n}]}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )
    holds = [
        {"target": "decoy_engine:run_pipeline", "label": "engine", "swallow": "raise"},
        {
            "target": "decoy.cli._token_vault:LocalTokenVault.discard_unwritten",
            "when": "before",
            "label": "cleanup",
        },
    ]
    running = cli(["tokenize", "k.yaml", "--vault", "vault.db", "--json"], holds)
    running.held("engine")
    running.signal(signal.SIGTERM)
    running.held("cleanup")

    running.signal(second)
    running.let_go()

    assert running.wait() == 143, running.err
    assert not (project.root / "vault.db").exists()


@pytest.mark.parametrize("closed", [1, 2], ids=["stdout", "stderr"])
def test_a_stream_closed_before_the_start_keeps_the_exit_of_the_signal(
    project, cli, closed
) -> None:
    running = cli(["run", "p", "--json"], [WRITTEN], closed=closed)
    running.held("written")

    running.signal(signal.SIGTERM)

    code = running.wait()
    assert code == 143, running.err + running.out
