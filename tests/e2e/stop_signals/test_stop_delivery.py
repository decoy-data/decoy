"""Where the hold begins, how a held delivery can still be ended, and who else must hear a stop."""

from __future__ import annotations

import os
import select
import signal
import sys
import time

import pytest

from tests.e2e.stop_signals._harness import WRITTEN, Project
from tests.e2e.stop_signals.test_stop_result import STOPS, SWAPPED, _holding_import, _two_tables

VAULTED = {"target": "decoy.cli.run._execute:_commit_vault", "label": "vault"}
PUBLISHED = {"target": "decoy.cli.io._delivery:publish_one", "label": "published"}
# The pass-through of a host without the folder lock, with the tables returned resident.
RESIDENT = (
    {"target": "decoy.cli.io._delivery:strict_route", "value": False},
    {"target": "decoy.cli.run._execute:open_target_sink", "value": None},
)
ROUTES = {
    "project": ((), ()),
    "out-dir": (("--out-dir", "od"), ()),
    "pass-through": ((), RESIDENT),
}
NOTICE = b"a delivery is being finished"


def _vaulted(project: Project) -> None:
    path = project.root / "pipelines" / "p" / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("strategy: redact}", "strategy: redact, vault: true, namespace: n}"),
        encoding="utf-8",
    )


def _generating(project: Project) -> None:
    folder = project.root / "pipelines" / "made"
    folder.mkdir(parents=True)
    (folder / "pipeline.yaml").write_text(
        "version: 2\n"
        "global_settings: {mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources: {}\n"
        "tables:\n"
        "  - {name: t, row_count: 5, generate_columns: [{name: n, type: sequence, start: 1, step: 1}]}\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )


def _outputs(project: Project) -> list[str]:
    return [name for name in project.files() if name.endswith(("t.csv", "u.csv", "p.csv"))]


@pytest.mark.parametrize("route", list(ROUTES))
def test_a_stop_while_the_tables_are_staged_leaves_no_vault_and_no_output(
    project, cli, route
) -> None:
    _vaulted(project)
    flags, holds = ROUTES[route]
    args = ["run", "p", "--vault", "v.db", *flags]
    running = cli(args, [*holds, WRITTEN])
    running.held("written")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert not (project.root / "v.db").exists()
    assert _outputs(project) == []
    again = cli(args, list(holds))
    assert again.wait() == 0, again.err


@pytest.mark.parametrize("route", ["out-dir", "pass-through"])
def test_a_stop_after_the_vault_still_delivers_the_tables(project, cli, route) -> None:
    _vaulted(project)
    flags, holds = ROUTES[route]
    running = cli(["run", "p", "--vault", "v.db", *flags], [*holds, VAULTED])
    running.held("vault")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    assert (project.root / "v.db").exists()
    assert len(_outputs(project)) == 1


def test_a_stop_between_two_resident_tables_delivers_both(project, cli) -> None:
    _two_tables(project)
    running = cli(["run", "two"], [*RESIDENT, PUBLISHED])
    running.held("published")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    assert len(_outputs(project)) == 2


def test_a_stop_while_the_second_resident_table_is_staged_publishes_neither(project, cli) -> None:
    _two_tables(project)
    running = cli(["run", "two"], [*RESIDENT, {**WRITTEN, "skip": 1}])
    running.held("written")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert _outputs(project) == []


def _noticed(running) -> None:
    """Wait for the line on stderr, so the next signal is known to be a further one."""
    seen, deadline = b"", time.monotonic() + 60
    while NOTICE not in seen:
        assert time.monotonic() < deadline, seen
        if select.select([running.proc.stderr], [], [], 0.1)[0]:
            chunk = os.read(running.proc.stderr.fileno(), 4096)
            assert chunk, seen
            seen += chunk


@pytest.mark.serial  # waits on the clock between signals
@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("command", [["run", "p"], ["run", "--all"]], ids=["run", "run-all"])
def test_a_third_signal_ends_a_delivery_that_is_stuck(project, cli, command, signum, code) -> None:
    holds = {"in_children": [SWAPPED]} if "--all" in command else {"holds": [SWAPPED]}
    running = cli(command, **holds)
    running.held("swapped")

    running.signal(signum)
    time.sleep(0.5)  # the first signal is taken before the second is sent
    running.signal(signum)
    _noticed(running)
    running.signal(signum)

    assert running.wait() == code
    assert not running.left_running()


def test_run_all_waits_a_bounded_time_for_a_stopped_child(project, cli) -> None:
    short = {"target": "decoy.ui.stop_signals:_CHILD_WAIT_S", "value": 1}
    running = cli(["run", "--all"], [short], in_children=[SWAPPED])
    running.held("swapped")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert not running.left_running()


@pytest.mark.parametrize(
    ("args", "swallow_at"),
    [
        (["run", "made", "--rows", "2"], "decoy.cli.run._prepare:refuse_preview"),
        (["run", "--all"], "decoy.cli.project._run_all:_project_or_fail"),
    ],
    ids=["rows", "run-all"],
)
def test_a_swallowed_stop_starts_no_engine_call_and_no_child(
    project, cli, args, swallow_at
) -> None:
    if "--rows" in args:
        _generating(project)
    started = project.root / "home" / "started"
    called = "decoy_engine:run_pipeline" if "--rows" in args else "subprocess:Popen"
    holds = [
        {"target": swallow_at, "label": "early", "swallow": "return"},
        {"target": called, "mark": str(started)},
    ]
    running = cli(args, holds)
    running.held("early")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert not started.exists()


def test_a_stop_while_a_batch_worker_loads_prints_no_traceback(project, cli) -> None:
    env = _holding_import(project, "typer", only_worker=True)
    running = cli(["run", "--all"], env=env)
    running.held("import")

    running.signal_group(signal.SIGINT)

    assert running.wait() == 130, running.err
    assert "Traceback" not in running.err


@pytest.mark.parametrize(
    ("orig_argv", "argv", "handles"),
    [
        (["python", "-I", "-m", "decoy", "run"], ["-m", "run"], True),
        (["python", "-mdecoy", "run"], ["-m", "run"], True),
        (["python", "-m", "runner", "-m", "decoy"], ["-m", "-m", "decoy"], False),
    ],
    ids=["module", "joined", "another-module"],
)
def test_only_the_module_the_interpreter_runs_is_the_decoy_process(
    monkeypatch, orig_argv, argv, handles
) -> None:
    import decoy

    asked: list[int] = []
    monkeypatch.setattr(sys, "orig_argv", orig_argv)
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(decoy, "_stop_early", lambda: asked.append(1))

    decoy._stop_early_as_module()

    assert bool(asked) is handles


def test_only_the_early_handler_itself_gives_way() -> None:
    from decoy.ui import stop_signals

    def other(signum, frame):  # a handler of somebody else that claims to be replaceable
        return None

    other.replaces_default = True  # type: ignore[attr-defined]
    before = signal.signal(signal.SIGTERM, other)
    try:
        with stop_signals.handled():
            assert signal.getsignal(signal.SIGTERM) is other
    finally:
        signal.signal(signal.SIGTERM, before)
