"""Where the hold starts, what a withheld run leaves, and how run --all tells a stop."""

from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest

from tests.e2e.stop_signals._harness import WRITTEN
from tests.e2e.stop_signals.test_stop_delivery import RESIDENT, _vaulted
from tests.e2e.stop_signals.test_stop_result import SWAPPED

pytestmark = pytest.mark.serial  # waits on the clock and on other processes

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
    assert [p["name"] for p in json.loads(running.out)["pipelines"]] == ["p"]


def test_a_worker_hears_one_stop_from_its_parent_alone(project, cli) -> None:
    running = cli(["run", "--all", "--json"], in_children=[SWAPPED])
    worker = running.held("swapped")
    assert os.getpgid(worker) != os.getpgid(running.proc.pid)

    running.signal_group(signal.SIGTERM)  # reaches the parent's group, not the worker's
    time.sleep(0.5)
    running.let_go()

    assert running.wait() == 143, running.err
    assert "a delivery is being finished" not in running.err


def _gone(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
        return stat.rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.parametrize("how", ["parent", "group"])
def test_a_parent_killed_hard_leaves_no_worker(project, cli, how) -> None:
    running = cli(["run", "--all"], in_children=[WRITTEN])
    worker = running.held("written")

    if how == "group":
        running.signal_group(signal.SIGKILL)
    else:
        running.signal(signal.SIGKILL)
    running.proc.wait(timeout=30)

    deadline = time.monotonic() + 15
    while not _gone(worker):
        assert time.monotonic() < deadline, "the worker is still there"
        time.sleep(0.1)
