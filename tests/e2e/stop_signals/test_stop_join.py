"""A stopped `--all` keeps its receipts, stdout keeps one whole document, and a run one word."""

from __future__ import annotations

import json
import os
import signal
import sys
import time

import pytest

from tests.e2e.stop_signals._harness import WRITTEN
from tests.e2e.stop_signals.test_stop_result import STOPS, SWAPPED


def _outputs(project, name: str) -> list:
    return list((project.root / "out" / name).rglob("*.csv"))


@pytest.mark.serial  # it waits on the clock
@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_stopped_run_all_keeps_the_receipt_of_a_delivered_pipeline(
    project, cli, signum, code
) -> None:
    project.pipeline("q")
    running = cli(["run", "--all", "--json"], in_children=[SWAPPED])
    running.held("swapped")

    running.signal(signum)
    time.sleep(0.5)  # the parent has told the child before it goes on
    running.let_go()

    assert running.wait() == code, running.err
    document = json.loads(running.out)  # one object and nothing else
    [first] = document["pipelines"]
    assert (first["name"], first["status"], first["exit_code"]) == ("p", "ok", 0), first
    assert first["result"]["delivery"]["outcome"] == "delivered"
    assert (document["status"], document["exit_code"]) == ("cancelled", code), document
    assert document["not_run"] == ["q"]
    assert _outputs(project, "p") and not _outputs(project, "q")


def test_a_stopped_run_all_announces_no_pipeline_it_will_not_run(project, cli) -> None:
    project.pipeline("q")
    running = cli(["run", "--all"], in_children=[WRITTEN])
    running.held("written")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert "(1 of 2)" in running.err and "(2 of 2)" not in running.err


def test_a_stopped_run_all_records_the_cancelled_child(project, cli) -> None:
    project.pipeline("q")
    running = cli(["run", "--all", "--json"], in_children=[WRITTEN])
    running.held("written")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    document = json.loads(running.out)
    [first] = document["pipelines"]
    assert (first["status"], first["exit_code"]) == ("cancelled", 143), first
    assert document["status"] == "cancelled" and document["not_run"] == ["q"]


def test_a_child_stopped_alone_after_it_delivered_keeps_its_receipt(project, cli) -> None:
    project.pipeline("q")
    running = cli(["run", "--all", "--json"], in_children=[SWAPPED])
    child = running.held("swapped")

    os.kill(child, signal.SIGTERM)
    running.let_go()
    running.held("swapped")  # the next pipeline starts: only the first child was stopped
    running.let_go()

    assert running.wait() == 0, running.err
    document = json.loads(running.out)
    assert [(p["status"], p["exit_code"]) for p in document["pipelines"]] == [("ok", 0)] * 2
    assert "not_run" not in document


# -- one owner of stdout -----------------------------------------------------------------------


def _small_pipe() -> tuple[int, int]:
    import fcntl

    read, write = os.pipe()
    fcntl.fcntl(write, fcntl.F_SETPIPE_SZ, 4096)
    return read, write


def _until_full(read: int) -> None:
    import fcntl
    import struct
    import termios

    deadline = time.monotonic() + 60
    while struct.unpack("i", fcntl.ioctl(read, termios.FIONREAD, b"\0" * 4))[0] < 4096:
        assert time.monotonic() < deadline, "the document never filled the pipe"
        time.sleep(0.05)


DOCUMENTS = {
    "envelope": ["schema", "--json"],
    "plain": ["schema"],
    "by-name": ["schema", "--json", "--output", "/dev/stdout"],
}


@pytest.mark.serial  # it waits on the clock
@pytest.mark.skipif(sys.platform != "linux", reason="needs a pipe of a known size")
@pytest.mark.parametrize("form", list(DOCUMENTS))
def test_a_stop_while_a_document_is_written_leaves_it_whole(project, cli, form) -> None:
    read, write = _small_pipe()
    running = cli(DOCUMENTS[form], stdout=write)
    os.close(write)
    _until_full(read)

    running.signal(signal.SIGTERM)
    time.sleep(0.5)
    with os.fdopen(read, "rb") as reader:
        text = reader.read()

    assert running.proc.wait(timeout=120) == 143
    json.loads(text)  # one whole object and nothing after it


@pytest.mark.serial  # it waits on the clock
@pytest.mark.skipif(sys.platform != "linux", reason="needs a pipe of a known size")
@pytest.mark.parametrize("form", list(DOCUMENTS))
def test_a_second_signal_ends_a_write_nobody_reads(project, cli, form) -> None:
    read, write = _small_pipe()
    running = cli(DOCUMENTS[form], stdout=write)
    os.close(write)
    try:
        _until_full(read)

        running.signal(signal.SIGTERM)
        time.sleep(0.5)
        running.signal(signal.SIGINT)

        assert running.proc.wait(timeout=60) == 143  # the first signal decides
        assert b"the output is not complete" in running.proc.stderr.read()
    finally:
        os.close(read)


def test_the_outcome_of_a_completed_run_is_one_word(monkeypatch) -> None:
    from decoy.cli.run import _deliver

    for blocked, word in ((False, "ok"), (True, "findings")):
        monkeypatch.setattr(_deliver, "blocking_failed", lambda ctx, blocked=blocked: blocked)
        assert _deliver.completed_outcome(object()) == word
