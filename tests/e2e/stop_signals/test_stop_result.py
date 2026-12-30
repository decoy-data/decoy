"""What a stopped run says matches what is on disk, and a stop in start-up exits by the signal."""

from __future__ import annotations

import json
import os
import signal
import sys

import pytest

from tests.e2e.stop_signals._harness import STAGED, WRITTEN, Project

STOPS = [
    pytest.param(signal.SIGTERM, 143, id="sigterm"),
    pytest.param(signal.SIGHUP, 129, id="sighup"),
    pytest.param(signal.SIGINT, 130, id="ctrl-c"),
]
# `LATEST` has moved and the engine has not yet told the run which files that delivered.
SWAPPED = {
    "target": "decoy.cli.io._delivery:DeliverySink._reconcile",
    "when": "before",
    "label": "swapped",
}


def _two_tables(project: Project) -> None:
    folder = project.root / "pipelines" / "two"
    folder.mkdir(parents=True)
    source = "{type: file, format: csv, has_header: true, path: ../../data.csv}"
    (folder / "pipeline.yaml").write_text(
        "version: 2\n"
        "global_settings: {mask_secret_ref: 'env:QA_SECRET'}\n"
        f"sources: {{t: {source}, u: {source}}}\n"
        "tables:\n"
        "  - {name: t, columns: [{name: a, strategy: redact}]}\n"
        "  - {name: u, columns: [{name: a, strategy: redact}]}\n"
        "targets:\n"
        "  t: {type: file, format: csv, path: t.csv}\n"
        "  u: {type: file, format: csv, path: u.csv}\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_stop_during_delivery_reports_what_was_delivered(project, cli, signum, code) -> None:
    _two_tables(project)
    running = cli(["run", "two", "--json", "--result", "r.json"], [SWAPPED])
    running.held("swapped")

    running.signal(signum)
    running.let_go()

    assert running.wait() == code, running.err
    for document in (
        json.loads(running.out)["result"],
        json.loads((project.root / "r.json").read_text()),
    ):
        assert document["status"] == "succeeded", document
        assert document["delivery"]["outcome"] == "delivered"
        assert [t["delivery"]["state"] for t in document["tables"]] == ["delivered", "delivered"]
    pointer = project.root / "out" / "two" / "LATEST"
    delivered = project.root / "out" / "two" / pointer.read_text(encoding="utf-8").strip()
    assert sorted(p.name for p in delivered.glob("*.csv")) == ["t.csv", "u.csv"]


def test_a_stop_during_delivery_still_prints_the_card(project, cli) -> None:
    _two_tables(project)
    running = cli(["run", "two"], [SWAPPED])
    running.held("swapped")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    assert "t.csv" in running.out and "u.csv" in running.out


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_stop_a_library_swallowed_before_the_engine_ran_is_still_a_stop(
    project, cli, signum, code
) -> None:
    """A finalizer or a lazy import can swallow the interrupt of start-up; the run looks again."""
    early = {"target": "decoy.cli.run._flow:_note_leftover_scratch", "label": "early"}
    running = cli(["run", "p", "--json"], [{**early, "swallow": "return"}])
    running.held("early")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert json.loads(running.out)["result"]["status"] == "cancelled"
    assert project.files() == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_an_interrupt_out_of_compiled_text_still_exits_with_the_code(
    project, cli, signum, code
) -> None:
    """CPython ends a process by SIGINT when an interrupt left code that `exec` compiled."""
    hold = {"target": "decoy_engine:run_pipeline", "label": "engine", "when": "before"}
    running = cli(["run", "p"], [{**hold, "in_exec": True}])
    running.held("engine")

    running.signal(signum)

    assert running.wait() == code, running.err


# Code for a child that waits while it imports NAME, before any command code has run.
HOLD_AN_IMPORT = """
import importlib.abc, os, select, sys


class Hold(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != NAME:
            return None
        sys.meta_path.remove(self)
        release = os.open(RELEASE, os.O_RDONLY | os.O_NONBLOCK)
        ready = os.open(READY, os.O_WRONLY)
        os.write(ready, f"import {os.getpid()}\\\\n".encode())
        os.close(ready)
        while not (select.select([release], [], [], 0.05)[0] and os.read(release, 1)):
            pass
        os.close(release)
        return None


sys.meta_path.insert(0, Hold())
"""
ENTRIES = {
    "module": [sys.executable, "-m", "decoy"],
    "script": [sys.executable, "-c", "from decoy._start import main; main()"],
}


def _holding_import(project: Project, name: str) -> dict[str, str]:
    """The environment of a child that waits while it imports `name`: a `sitecustomize` module on
    its path, with the values of this test as constants."""
    folder = project.root / "home" / "held"
    folder.mkdir(parents=True)
    values = {
        "NAME": name,
        "READY": str(project.root / "home" / "ready"),
        "RELEASE": str(project.root / "home" / "release"),
    }
    head = "".join(f"{key} = {value!r}\n" for key, value in values.items())
    (folder / "sitecustomize.py").write_text(head + HOLD_AN_IMPORT, encoding="utf-8")
    existing = project.env.get("PYTHONPATH")
    path = str(folder) if not existing else f"{folder}{os.pathsep}{existing}"
    return {**project.env, "PYTHONPATH": path}


@pytest.mark.parametrize("entry", list(ENTRIES))
@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_stop_while_decoy_loads_exits_with_the_code(project, cli, entry, signum, code) -> None:
    env = _holding_import(project, "typer")
    running = cli(["list", "strategies"], run_as=ENTRIES[entry], env=env)
    running.held("import")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert "Traceback" not in running.err


def _stopped_document(running, code: int) -> None:
    assert running.wait() == code, running.err
    document = json.loads(running.out)  # one object and nothing else
    assert (document["status"], document["code"]) == ("error", "run_cancelled"), document


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize(
    ("args", "hold"),
    [
        (["fit", "data.csv", "--has-header", "-o", "s.json", "--json"], STAGED),
        (
            ["scan", "data.csv", "--has-header", "--json"],
            {"target": "decoy_engine:scan_sources", "when": "before", "label": "scan"},
        ),
    ],
    ids=["fit", "scan"],
)
def test_a_stopped_command_other_than_run_writes_one_document(
    project, cli, args, hold, signum, code
) -> None:
    running = cli(args, [hold])
    running.held(hold["label"])

    running.signal(signum)

    _stopped_document(running, code)


def test_a_stopped_run_all_writes_one_document(project, cli) -> None:
    project.pipeline("q")
    running = cli(["run", "--all", "--json"], in_children=[WRITTEN])
    running.held("written")

    running.signal(signal.SIGTERM)

    _stopped_document(running, 143)


@pytest.mark.parametrize("args", [["list", "strategies"], ["run", "p"]], ids=["list", "run"])
def test_both_streams_closed_exit_as_a_lost_output_does(project, cli, args) -> None:
    """`decoy ... 2>&1 | head`: the reader of both streams is gone."""
    running = cli(args, run_as=[sys.executable, "-c", CLOSE_BOTH], env=project.env)

    assert running.proc.wait(timeout=120) == 3


# The streams of the child are one pipe that nobody reads.
CLOSE_BOTH = (
    "import os, sys\n"
    "r, w = os.pipe(); os.close(r); os.dup2(w, 1); os.dup2(w, 2); os.close(w)\n"
    "from decoy._start import main; main()\n"
)
