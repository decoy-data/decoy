"""A run ended by SIGTERM or SIGHUP cleans up as Ctrl-C does, and publishes nothing."""

from __future__ import annotations

import json
import os
import signal
import stat

import pytest

from tests.e2e.stop_signals._harness import SNAPSHOT, STAGED, WRITTEN, Project

STOPS = [
    pytest.param(signal.SIGTERM, 143, id="sigterm"),
    pytest.param(signal.SIGHUP, 129, id="sighup"),
    pytest.param(signal.SIGINT, 130, id="ctrl-c"),
]

MODES = {
    "project": ["run", "p"],
    "file": ["run", "pipelines/p/pipeline.yaml"],
    "chunked": ["run", "p", "--chunked"],
    "out-dir": ["run", "p", "--out-dir", "fixed"],
    "sample": ["run", "p", "--sample", "2"],
}


def _nothing_left(project: Project, running) -> None:
    assert project.scratch() == []
    assert project.files() == []
    assert list((project.root / ".decoy").rglob("*.csv")) == []
    assert not running.left_running()


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_the_duckdb_snapshot_is_private_and_removed(project, cli, signum, code) -> None:
    running = cli(["run", "p", "--duckdb-source", project.duckdb()], [SNAPSHOT])
    running.held("snapshot")
    [snapshot] = [p for p in project.tmp.rglob("*.parquet")]
    assert stat.S_IMODE(snapshot.stat().st_mode) == 0o600
    assert stat.S_IMODE(snapshot.parent.stat().st_mode) == 0o700

    running.signal(signum)

    assert running.wait() == code, running.err
    _nothing_left(project, running)


@pytest.mark.parametrize("mode", list(MODES))
@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_staged_output_is_not_published(project, cli, signum, code, mode) -> None:
    running = cli(MODES[mode], [WRITTEN])
    running.held("written")
    assert list(project.root.rglob(".*.tmp"))  # the output is there under its temporary name

    running.signal(signum)

    assert running.wait() == code, running.err
    assert "Traceback" not in running.err
    _nothing_left(project, running)


def test_an_old_output_is_kept(project, cli) -> None:
    old = project.root / "pipelines" / "p" / "p.csv"
    old.write_text("a\nold\n", encoding="utf-8")
    running = cli(["run", "pipelines/p/pipeline.yaml"], [WRITTEN])
    running.held("written")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert old.read_text(encoding="utf-8") == "a\nold\n"
    assert sorted(p.name for p in old.parent.iterdir()) == ["p.csv", "pipeline.yaml"]


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_json_reports_a_cancelled_run_with_the_exit_of_the_process(
    project, cli, signum, code
) -> None:
    running = cli(["run", "p", "--json", "--result", "result.json"], [WRITTEN])
    running.held("written")

    running.signal(signum)

    assert running.wait() == code, running.err
    result = json.loads(running.out)["result"]
    assert (result["status"], result["exit_code"]) == ("cancelled", code)
    assert result["failure"]["reason"]["code"] == "run_cancelled"
    assert json.loads((project.root / "result.json").read_text())["exit_code"] == code


# Calls into native code: a library there may take the interrupt and go on, or report it as its
# own error. DuckDB does the second.
ENGINE_CALL = {"target": "decoy_engine:run_pipeline", "label": "engine"}
DUCKDB_COPY = {"target": "decoy.cli._duckdb_source:create_private_empty", "label": "duckdb"}


def _vault_pipeline(project: Project) -> None:
    (project.root / "v.yaml").write_text(
        "version: 2\n"
        "global_settings: {seed: 1, mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources: {t: {type: file, format: csv, has_header: true, path: data.csv}}\n"
        "tables: [{name: t, columns: [{name: a, strategy: hash, namespace: n, vault: true}]}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("swallow", ["raise", "return"])
def test_an_interrupt_lost_in_the_engine_commits_and_publishes_nothing(
    project, cli, swallow, signum, code
) -> None:
    _vault_pipeline(project)
    args = ["run", "v.yaml", "--vault", "vault.db", "--out-dir", "o", "--json"]
    running = cli(args, [{**ENGINE_CALL, "swallow": swallow}])
    running.held("engine")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert json.loads(running.out)["result"]["status"] == "cancelled"
    assert not (project.root / "vault.db").exists()
    assert not (project.root / "o" / "t.csv").exists()
    assert project.scratch() == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_an_interrupt_duckdb_reports_as_its_own_error_ends_the_run(
    project, cli, signum, code
) -> None:
    hold = {**DUCKDB_COPY, "swallow": "raise"}
    running = cli(["run", "p", "--json", "--duckdb-source", project.duckdb()], [hold])
    running.held("duckdb")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert json.loads(running.out)["result"]["status"] == "cancelled"
    _nothing_left(project, running)


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize(
    "extra", [["--rows", "2"], ["--explain-plan"]], ids=["preview", "explain-plan"]
)
def test_a_stopped_preview_or_plan_prints_no_success(project, cli, extra, signum, code) -> None:
    (project.root / "g.yaml").write_text(
        "version: 2\n"
        "global_settings: {seed: 1}\n"
        "sources: {}\n"
        "tables: [{name: t, row_count: 5, generate_columns: "
        "[{name: qacolumn, type: sequence, start: 1}]}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )
    rows = extra[0] == "--rows"
    call = "decoy_engine:run_pipeline" if rows else "decoy_engine:explain_pipeline"
    running = cli(
        ["run", "g.yaml", *extra], [{"target": call, "label": "engine", "swallow": "return"}]
    )
    running.held("engine")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert "qacolumn" not in running.out
    assert project.files() == ["g.yaml"]


@pytest.mark.parametrize(
    ("args", "expected"),
    [(["fit", "data.csv", "-o", "snapshot.json"], 143)],
    ids=["fit"],
)
def test_other_commands_end_the_same_way(project, cli, args, expected) -> None:
    running = cli(args, [STAGED])
    running.held("staged")

    running.signal(signal.SIGTERM)

    assert running.wait() == expected, running.err
    assert project.files() == []
    assert not running.left_running()


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a pseudo terminal")
def test_a_closed_terminal_still_cleans_up(project, cli) -> None:
    """SIGHUP arrives with the terminal gone, so every write during the clean-up fails."""
    leader, follower = os.openpty()
    try:
        running = cli(
            ["run", "p", "--duckdb-source", project.duckdb()], [SNAPSHOT], terminal=follower
        )
        running.held("snapshot")
    finally:
        os.close(leader)
        os.close(follower)

    running.signal(signal.SIGHUP)

    assert running.proc.wait(timeout=120) == 129
    _nothing_left(project, running)
