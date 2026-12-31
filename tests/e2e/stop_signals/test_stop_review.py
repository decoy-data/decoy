"""Where the hold starts, what a withheld run leaves, and how run --all tells a stop."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.e2e.stop_signals._harness import WRITTEN
from tests.e2e.stop_signals.test_stop_delivery import RESIDENT, _vaulted
from tests.e2e.stop_signals.test_stop_result import SWAPPED, _holding_import, _two_tables

STAGING_EVIDENCE = {
    "target": "decoy.cli.io._delivery:PreVisible.write_attempts",
    "when": "before",
    "label": "attempts",
}
NO_REPORT = {"target": "decoy.cli.run._deliver:_report_missing", "value": True}


def test_a_stop_while_the_evidence_is_staged_ends_at_once(project, cli) -> None:
    running = cli(["run", "p"], [STAGING_EVIDENCE])
    running.held("attempts")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert not (project.root / "out" / "p" / "LATEST").exists()


@pytest.mark.parametrize(
    ("flags", "holds"),
    [((), RESIDENT), (("--out-dir", "od"), ())],
    ids=["pass-through", "out-dir"],
)
def test_a_withheld_run_is_findings_and_leaves_no_vault(project, cli, flags, holds) -> None:
    _vaulted(project)
    args = ["run", "p", "--vault", "v.db", "--json", *flags]
    running = cli(args, [*holds, NO_REPORT])

    assert running.wait() == 4, running.out + running.err
    assert json.loads(running.out)["status"] == "findings"
    assert not (project.root / "v.db").exists()
    assert not [n for n in project.files() if n.endswith("p.csv")]
    again = cli(args, list(holds))
    assert again.wait() == 0, again.out + again.err


@pytest.mark.serial  # it waits on the clock
def test_a_second_signal_ends_a_run_that_only_notifies(project, cli) -> None:
    notifying = {
        "target": "decoy.cli.run._flow:_dispatch_run_notifications",
        "when": "before",
        "label": "notify",
    }
    running = cli(["run", "p"], [notifying])
    running.held("notify")

    running.signal(signal.SIGTERM)
    time.sleep(0.5)
    running.signal(signal.SIGINT)

    assert running.wait() == 143, running.err
    assert "the output is not complete" in running.err


@pytest.mark.parametrize("fails", ["recovery", "publication"])
def test_a_fixed_folder_that_cannot_publish_leaves_no_vault(project, cli, fails) -> None:
    _vaulted(project)
    broken = {
        "recovery": [{"target": "decoy.cli.io._batch:BatchStage._retry_recovery", "raises": 5}],
        "publication": [{"target": "decoy._atomic_batch:_link_backup", "fail": True}],
    }[fails]
    args = ["run", "p", "--out-dir", "od", "--vault", "v.db"]
    running = cli(args, broken)

    assert running.wait() != 0, running.out
    assert not (project.root / "v.db").exists()
    again = cli(args)
    assert again.wait() == 0, again.out + again.err


# Faults that come after the vault is written.
AFTER_THE_VAULT = {
    "journal": (
        ("--out-dir", "od"),
        ({"target": "decoy._atomic_batch:_before_commit", "fail": True},),
    ),
    "first-table": (
        (),
        (*RESIDENT, {"target": "decoy.cli.io._delivery:publish_one", "fail": True}),
    ),
}


@pytest.mark.parametrize("fault", list(AFTER_THE_VAULT))
def test_a_publication_that_shows_nothing_takes_its_vault_back(project, cli, fault) -> None:
    _vaulted(project)
    flags, holds = AFTER_THE_VAULT[fault]
    args = ["run", "p", "--vault", "v.db", *flags]
    running = cli(args, list(holds))

    assert running.wait() != 0, running.out
    assert not (project.root / "v.db").exists()
    again = cli(args)
    assert again.wait() == 0, again.out + again.err


def test_a_later_table_that_fails_keeps_the_vault_of_the_one_in_place(project, cli) -> None:
    _two_tables(project)
    path = project.root / "pipelines" / "two" / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("strategy: redact}", "strategy: redact, vault: true, namespace: n}"),
        encoding="utf-8",
    )
    second = {"target": "decoy.cli.io._delivery:publish_one", "fail": True, "skip": 1}
    running = cli(["run", "two", "--vault", "v.db"], [*RESIDENT, second])

    assert running.wait() != 0, running.out
    assert [n for n in project.files() if n.endswith("t.csv")]
    assert (project.root / "v.db").exists()
    assert "layout.vault_kept" in running.err, running.err


SECOND_TABLE_FAILS = {"target": "decoy._atomic:_publish", "fail_for": "u.csv"}
ROLL_BACK = {
    "clean": ((), True),  # begun is enough: nothing rests on a roll-back reaching the disk
    "one-table-stuck": (({"target": "decoy._atomic:restore_file", "fail": True},), True),
    "interrupted": (({"target": "decoy._atomic:restore_file", "interrupt": True},), True),
}


@pytest.mark.parametrize("roll_back", list(ROLL_BACK))
def test_the_vault_stays_once_a_replacement_began(project, cli, roll_back) -> None:
    _two_tables(project)
    path = project.root / "pipelines" / "two" / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("strategy: redact}", "strategy: redact, vault: true, namespace: n}"),
        encoding="utf-8",
    )
    folder = project.root / "od"
    folder.mkdir(mode=0o700)
    for name in ("t.csv", "u.csv"):
        (folder / name).write_text("a\nold\n", encoding="utf-8")
    broken, kept = ROLL_BACK[roll_back]
    running = cli(
        ["run", "two", "--out-dir", "od", "--vault", "v.db"], [SECOND_TABLE_FAILS, *broken]
    )

    assert running.wait() != 0, running.out
    assert (project.root / "v.db").exists() is kept, running.err
    assert "layout.vault_kept" in running.err, running.err
    said = " ".join(running.err.split())
    assert "files that this run masked may need it. Use another --vault path" in said, said
    assert "remove" not in said, said


@pytest.mark.parametrize("roll_back", ["clean", "one-table-stuck"])
def test_a_roll_back_says_nothing_was_delivered_only_when_it_is_whole(
    project, cli, roll_back
) -> None:
    _two_tables(project)
    folder = project.root / "od"
    folder.mkdir(mode=0o700)
    for name in ("t.csv", "u.csv"):
        (folder / name).write_text("a\nold\n", encoding="utf-8")
    broken, _ = ROLL_BACK[roll_back]
    running = cli(["run", "two", "--out-dir", "od"], [SECOND_TABLE_FAILS, *broken])

    assert running.wait() != 0, running.out
    said = " ".join((running.err + running.out).split())
    stuck = roll_back == "one-table-stuck"
    assert ("the output may be incomplete (" in said) is stuck, said
    assert ("nothing was delivered" in said) is not stuck, said
    if stuck:  # its journal is left; a run that cannot recover it delivers nothing itself
        again = cli(["run", "two", "--out-dir", "od"], broken)
        assert again.wait() != 0, again.out
        said = " ".join((again.err + again.out).split())
        assert "the output may be incomplete (" in said, said
        assert "nothing was delivered" not in said, said


def test_one_table_that_may_be_in_place_keeps_its_vault(project, cli) -> None:
    """A table published by itself, whose roll-back could not remove it."""
    _vaulted(project)
    holds = [
        *RESIDENT,
        {"target": "decoy._atomic:_publish", "fail_for": "p.csv"},
        {"target": "decoy._atomic:_rollback", "value": [[], ["p.csv"]]},
    ]
    running = cli(["run", "p", "--vault", "v.db"], holds)

    assert running.wait() != 0, running.out
    assert (project.root / "v.db").exists()
    assert "layout.vault_kept" in running.err, running.err


@pytest.mark.parametrize("mode", [("--quiet",), ("--json",)], ids=["quiet", "json"])
def test_a_kept_vault_is_always_said(project, cli, mode) -> None:
    _two_tables(project)
    path = project.root / "pipelines" / "two" / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("strategy: redact}", "strategy: redact, vault: true, namespace: n}"),
        encoding="utf-8",
    )
    args = ["run", "two", "--out-dir", "od", "--vault", "v.db", *mode]
    running = cli(args, [SECOND_TABLE_FAILS])

    assert running.wait() != 0, running.out
    assert running.err.count("layout.vault_kept") == 1, running.err
    said = running.err + running.out
    assert "the output may be incomplete; the vault was kept" in " ".join(said.split()), said
    assert "nothing was delivered" not in said, said
    if "--json" in mode:
        warnings = json.loads(running.out)["result"]["warnings"]
        assert "layout.vault_kept" in [w["code"] for w in warnings], warnings


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="folder modes")
def test_a_vault_that_cannot_be_removed_is_said(project, cli) -> None:
    _vaulted(project)
    keep = project.root / "keep"
    keep.mkdir(mode=0o700)
    fault = {"target": "decoy._atomic_batch:_before_commit", "lock_folder": str(keep)}
    args = ["run", "p", "--out-dir", "od", "--vault", "keep/v.db", "--quiet"]
    running = cli(args, [fault])

    code = running.wait()
    keep.chmod(0o700)

    assert code != 0, running.out
    assert (keep / "v.db").exists()
    assert "layout.vault_kept" in running.err, running.err


def test_quarantine_failing_after_the_tables_keeps_the_vault(project, cli) -> None:
    _vaulted(project)
    fault = {"target": "decoy.cli.io.delivery._placers:Direct.publish_quarantine", "fail": True}
    running = cli(["run", "p", "--vault", "v.db"], [*RESIDENT, fault])

    assert running.wait() != 0, running.out
    assert [n for n in project.files() if n.endswith("p.csv")]
    assert (project.root / "v.db").exists(), running.err
    assert "layout.vault_kept" in running.err, running.err


def _in_a_worker(
    body: str, *, block_wake: bool = False, send: str = ""
) -> subprocess.CompletedProcess:
    """A process set up as a worker of `run --all`, with its parent's end of the pipe in `w`."""
    block = "signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGUSR1])\n" if block_wake else ""
    code = (
        "import os, signal, subprocess, sys, time\n"
        "from decoy.ui import stop_signals\n"
        f"{block}"
        "r, w = os.pipe()\n"
        "os.environ['_PARENT_STOP_FD'] = str(r)\n"
        "stop_signals.obey_parent()\n"
        f"{send}"
        f"{body}"
    )
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)


@pytest.mark.serial  # it waits on the clock
def test_a_worker_started_with_its_wake_blocked_still_hears_its_parent() -> None:
    done = _in_a_worker(
        "with stop_signals.handled():\n"
        "    os.close(w)\n"  # the parent is gone
        "    time.sleep(20)\n"
        "    print('deaf')\n",
        block_wake=True,
    )

    assert (done.returncode, done.stdout) == (143, ""), done.stderr


@pytest.mark.serial  # it waits on the clock
def test_every_stop_queued_before_the_handler_is_read_in_order() -> None:
    done = _in_a_worker(
        "with stop_signals.handled():\n"
        "    print(stop_signals.received(), len(stop_signals._told), flush=True)\n",
        send="os.write(w, bytes([signal.SIGINT, signal.SIGTERM]))\ntime.sleep(0.5)\n",
    )

    assert (done.returncode, done.stdout.split()) == (130, ["2", "0"]), done.stderr


@pytest.mark.serial  # it waits on the clock
def test_the_last_wait_for_a_killed_worker_has_an_end() -> None:
    """A grandchild that holds the worker's output open must not hold the parent."""
    worker = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'], stderr=subprocess.DEVNULL)\n"
        "print('{\\\"receipt\\\": 1}', flush=True)\n"
        "time.sleep(25)\n"
    )
    code = (
        "import os, signal, sys, threading\n"
        "from decoy.ui import stop_signals\n"
        "stop_signals._CHILD_WAIT_S = 1\n"
        "threading.Timer(3, os.kill, [os.getpid(), signal.SIGTERM]).start()\n"
        "with stop_signals.handled():\n"
        f"    done = stop_signals.run_child([sys.executable, '-c', {worker!r}], env=dict(os.environ))\n"
        "    print(done.stdout.strip(), flush=True)\n"
    )
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)

    assert time.monotonic() - started < 20, "the parent waited for the grandchild"
    assert (done.returncode, done.stdout.strip()) == (143, '{"receipt": 1}'), done.stderr


@pytest.mark.serial  # it waits on the clock
def test_a_stop_during_the_last_pipeline_is_the_outcome_of_run_all(project, cli) -> None:
    running = cli(["run", "--all", "--json"], in_children=[SWAPPED])
    running.held("swapped")

    running.signal(signal.SIGTERM)
    time.sleep(0.5)
    running.let_go()

    assert running.wait() == 143, running.err
    document = json.loads(running.out)
    assert (document["status"], document["exit_code"]) == ("cancelled", 143), document
    assert [p["status"] for p in document["pipelines"]] == ["ok"]


@pytest.mark.serial  # it waits on the clock
def test_the_summary_of_a_stopped_run_all_names_what_was_not_run(project, cli) -> None:
    project.pipeline("q")
    running = cli(["run", "--all"], in_children=[SWAPPED])
    running.held("swapped")

    running.signal(signal.SIGTERM)
    time.sleep(0.5)
    running.let_go()

    assert running.wait() == 143, running.err
    assert "Not run: q" in running.out, running.out + running.err
    assert "exited 0" not in running.out


def test_a_stop_while_the_summary_is_built_keeps_the_receipts(project, cli) -> None:
    built = {"target": "decoy.cli.project._run_all:_exit_summary", "label": "built"}
    running = cli(["run", "--all", "--json"], [built])
    running.held("built")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    document = json.loads(running.out)
    assert [p["name"] for p in document["pipelines"]] == ["p"]
    # Nothing was written when the stop came, so the document says it.
    assert (document["status"], document["exit_code"]) == ("cancelled", 143), document


@pytest.mark.serial  # it waits on the clock
def test_a_worker_hears_one_stop_from_its_parent_alone(project, cli) -> None:
    running = cli(["run", "--all", "--json"], in_children=[SWAPPED])
    worker = running.held("swapped")
    assert os.getpgid(worker) == os.getpgid(running.proc.pid)  # one group, as without --all

    running.signal_group(signal.SIGTERM)  # reaches both; the worker waits for the parent
    time.sleep(0.5)
    running.let_go()

    assert running.wait() == 143, running.err
    assert "a delivery is being finished" not in running.err


@pytest.mark.serial  # it waits on the clock
@pytest.mark.parametrize("to_group", [False, True], ids=["parent-alone", "group"])
def test_a_stop_before_the_workers_handler_ends_in_the_cancelled_document(
    project, cli, to_group
) -> None:
    env = _holding_import(project, "typer", only_worker=True)
    running = cli(["run", "--all", "--json"], env=env)
    running.held("import")

    (running.signal_group if to_group else running.signal)(signal.SIGTERM)
    time.sleep(0.5)
    running.let_go()

    assert running.wait() == 143, running.err
    [first] = json.loads(running.out)["pipelines"]
    assert (first["status"], first["exit_code"]) == ("cancelled", 143), first
    assert first["result"]["status"] == "cancelled"
    assert "Traceback" not in running.err


@pytest.mark.serial  # it waits on the clock
def test_a_stopped_and_resumed_batch_stops_and_resumes_its_worker(project, cli) -> None:
    running = cli(["run", "--all"], in_children=[WRITTEN])
    worker = running.held("written")

    running.signal_group(signal.SIGSTOP)  # what Ctrl-Z does to a job's group
    _wait_for(lambda: _state(worker) == "T", "the worker is not suspended")
    running.signal_group(signal.SIGCONT)
    _wait_for(lambda: _state(worker) != "T", "the worker is not resumed")
    running.let_go()

    assert running.wait() == 0, running.err


def _state(pid: int) -> str:
    """One letter for what a process does; `Z` when it is gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
        return stat.rsplit(")", 1)[1].split()[0]
    except OSError:
        pass
    done = subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True)
    return done.stdout.strip()[:1] or "Z"


def _wait_for(true, message: str) -> None:
    deadline = time.monotonic() + 20
    while not true():
        assert time.monotonic() < deadline, message
        time.sleep(0.1)


@pytest.mark.serial  # it waits on the clock
@pytest.mark.parametrize("when", ["start", "writing"])
def test_a_parent_killed_hard_leaves_no_worker_and_no_output(project, cli, when) -> None:
    if when == "start":
        env = _holding_import(project, "typer", only_worker=True)
        running = cli(["run", "--all"], env=env)
        worker = running.held("import")
    else:
        running = cli(["run", "--all"], in_children=[WRITTEN])
        worker = running.held("written")

    running.signal(signal.SIGKILL)
    running.proc.wait(timeout=30)
    if when == "start":
        running.let_go()

    _wait_for(lambda: _state(worker) == "Z", "the worker is still there")
    assert [n for n in project.files() if n.endswith("p.csv")] == []


def test_the_parents_pipe_is_not_handed_on_by_the_worker(tmp_path) -> None:
    code = (
        "import os, signal\n"
        "from decoy.ui.stop_signals import obey_parent\n"
        "read, write = os.pipe()\n"
        "os.set_inheritable(read, True)\n"
        "os.environ['_PARENT_STOP_FD'] = str(read)\n"
        "obey_parent()\n"
        "print(os.get_inheritable(read), '_PARENT_STOP_FD' in os.environ)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)

    assert done.stdout.split() == ["False", "False"], done.stderr
