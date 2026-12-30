"""Each place that holds rows while a command runs: there and private while the command works,
gone after SIGTERM or SIGHUP, with nothing published."""

from __future__ import annotations

import signal
import stat
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from tests.e2e.stop_signals._harness import STAGED, WRITTEN, Project

STOPS = [
    pytest.param(signal.SIGTERM, 143, id="sigterm"),
    pytest.param(signal.SIGHUP, 129, id="sighup"),
]
# Held just after the engine has written rows to a private folder of the run.
SUBSET_STAGE = {
    "target": "decoy_engine.fileaccess.adapters.arrow:write_output_table",
    "label": "subset-stage",
}
ARENA_SUBSET = {
    "target": "decoy_engine.execution.pipeline._subset_stage:stage_typed_sources",
    "label": "arena",
}
SPILL = {
    "target": "decoy_engine.execution.out_of_core._runner:mask_batch",
    "label": "spill",
    "skip": 3,  # past the parent table, so its keys are on disk
}


def _modes(paths: list[Path]) -> set[int]:
    return {stat.S_IMODE(path.stat().st_mode) for path in paths}


def _files(folder: Path, pattern: str) -> list[Path]:
    return [p for p in folder.rglob(pattern) if p.is_file()]


def _stop(running, label: str, signum: int, code: int) -> None:
    running.signal(signum)
    assert running.wait() == code, running.err
    assert not running.left_running()


def _finish(cli, args: list[str]) -> None:
    running = cli(args)
    assert running.wait() == 0, running.err


def _vault_project(project: Project) -> None:
    (project.root / "v.yaml").write_text(
        "version: 2\n"
        "global_settings: {seed: 1, mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources: {t: {type: file, format: csv, has_header: true, path: data.csv}}\n"
        "tables: [{name: t, columns: [{name: a, strategy: tokenize, namespace: n}]}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )
    (project.root / "f.yaml").write_text(
        (project.root / "v.yaml")
        .read_text(encoding="utf-8")
        .replace("data.csv", "digits.csv")
        .replace("strategy: tokenize", "strategy: fpe, provider_config: {charset: digits}"),
        encoding="utf-8",
    )
    (project.root / "digits.csv").write_text("a\n770000001\n770000002\n", encoding="utf-8")


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("command", ["unmask", "detokenize"])
def test_recovered_values_are_private_and_removed(project, cli, command, signum, code) -> None:
    _vault_project(project)
    if command == "unmask":
        _finish(cli, ["run", "f.yaml", "--out-dir", "masked"])
        args = ["unmask", "f.yaml", "masked/t.csv", "-o", "back.csv"]
    else:
        _finish(cli, ["tokenize", "v.yaml", "--vault", "vault.db", "--out-dir", "masked"])
        args = ["detokenize", "v.yaml", "masked/t.csv", "--vault", "vault.db", "-o", "back.csv"]
    running = cli(args, [STAGED])
    running.held("staged")
    [hidden] = project.root.glob(".back.csv.decoy-*.tmp")
    assert _modes([hidden]) == {0o600}

    _stop(running, "staged", signum, code)

    assert list(project.root.glob(".back.csv*")) == []
    assert not (project.root / "back.csv").exists()


def _linked_pipeline(project: Project, name: str, *, subset: bool, fmt: str = "csv") -> Path:
    parents = pa.table({"id": [f"k{i}" for i in range(5000)]})
    children = pa.table({"pid": [f"k{i % 5000}" for i in range(200_000)]})
    for stem, table in (("parent", parents), ("child", children)):
        if fmt == "csv":
            pacsv.write_csv(table, project.root / f"{stem}.csv")
        else:
            pq.write_table(table, project.root / f"{stem}.parquet")
    header = "has_header: true, " if fmt == "csv" else ""
    seeds = "subset: {seeds: [{table: p, mode: sample, key_columns: [id], count: 2000}]}\n"
    path = project.root / name
    path.write_text(
        "version: 2\n"
        "global_settings: {seed: 1, mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources:\n"
        f"  p: {{type: file, format: {fmt}, {header}path: parent.{fmt}}}\n"
        f"  c: {{type: file, format: {fmt}, {header}path: child.{fmt}}}\n"
        "tables:\n"
        "  - {name: p, columns: [{name: id, strategy: hash, namespace: k}]}\n"
        "  - {name: c, columns: [{name: pid, strategy: hash, namespace: k}]}\n"
        "relationships: [{parent: {table: p, columns: [id]}, "
        "children: [{table: c, columns: [pid]}], namespace: k, orphan_policy: preserve}]\n"
        + (seeds if subset else "")
        + "targets:\n"
        "  p: {type: file, format: csv, path: p.csv}\n"
        "  c: {type: file, format: csv, path: c.csv}\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_the_subset_command_stage_is_removed(project, cli, signum, code) -> None:
    _linked_pipeline(project, "s.yaml", subset=True, fmt="parquet")
    running = cli(["subset", "s.yaml", "-o", "cut"], [SUBSET_STAGE])
    running.held("subset-stage")
    [stage] = project.root.glob("_decoy_subset_stage_*")
    assert _files(stage, "*.parquet")
    assert _modes([stage]) == {0o700}  # closed to other users

    _stop(running, "subset-stage", signum, code)

    assert list(project.root.glob("_decoy_*")) == []
    assert list(project.root.glob("cut/*")) == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize(
    ("args", "hold"),
    [
        pytest.param(["run", "s.yaml", "--out-dir", "o"], ARENA_SUBSET, id="subset-in-pipeline"),
        pytest.param(["run", "s.yaml", "--sample", "3"], ARENA_SUBSET, id="sample"),
        pytest.param(
            ["run", "l.yaml", "--out-dir", "o", "--max-memory", "1MiB"], SPILL, id="spill"
        ),
    ],
)
def test_engine_scratch_is_removed(project, cli, args, hold, signum, code) -> None:
    _linked_pipeline(project, "s.yaml", subset=True)
    _linked_pipeline(project, "l.yaml", subset=False)
    running = cli(args, [hold])
    running.held(hold["label"])
    arenas = list(project.tmp.glob("decoy-arena-*"))
    held = [f for arena in arenas for f in _files(arena, "*") if f.name != ".decoy-arena"]
    assert held, "\n".join(project.scratch())
    assert _modes(arenas) == {0o700}

    _stop(running, hold["label"], signum, code)

    assert project.scratch() == []
    assert list(project.root.rglob("_decoy_*")) + list(project.root.rglob("._decoy_*")) == []
    assert list(project.root.rglob("sample-*")) == []
    assert list(project.root.glob("o/*")) == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_the_delivery_folders_of_a_run_are_removed(project, cli, signum, code) -> None:
    running = cli(["run", "p"], [WRITTEN])
    running.held("written")
    beside = list((project.root / "out" / "p").glob("._decoy_*"))
    assert beside, "no delivery folder while the run is open"
    assert _modes(beside) == {0o700}

    _stop(running, "written", signum, code)

    assert list((project.root / "out").rglob("._decoy_*")) == []
    assert project.files() == []
