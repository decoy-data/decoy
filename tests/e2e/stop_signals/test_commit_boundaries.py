"""A stopped command commits and publishes nothing more, and reports no success, wherever the
interrupt was lost."""

from __future__ import annotations

import contextlib
import signal
import sqlite3

import pytest

from tests.e2e.stop_signals._harness import WRITTEN, Project

STOPS = [
    pytest.param(signal.SIGTERM, 143, id="sigterm"),
    pytest.param(signal.SIGINT, 130, id="ctrl-c"),
]
# Lost in the engine, or in the code that writes a file after it.
ENGINE = {"target": "decoy_engine:run_pipeline", "label": "lost", "swallow": "return"}
STAGING = {"target": "decoy._atomic:create_exclusive", "label": "lost", "swallow": "return"}
WRITER = {**WRITTEN, "label": "lost", "swallow": "return"}
# After the engine returned and before the vault is committed.
BEFORE_VAULT = {**ENGINE, "target": "decoy.cli.run._execute:refuse_missing_targets"}
# While a batch of files is staged, before any of them is put in place.
BATCH = {**ENGINE, "target": "decoy._atomic:_stage_bytes"}


def _pipeline(project: Project, name: str, column: str, source: str = "data.csv") -> None:
    (project.root / name).write_text(
        "version: 2\n"
        "global_settings: {seed: 1, mask_secret_ref: 'env:QA_SECRET'}\n"
        f"sources: {{t: {{type: file, format: csv, has_header: true, path: {source}}}}}\n"
        f"tables: [{{name: t, columns: [{{name: a, {column}}}]}}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )


def _old(project: Project, *names: str) -> None:
    for name in names:
        (project.root / name).parent.mkdir(exist_ok=True)
        (project.root / name).write_text("old\n", encoding="utf-8")


def _kept(project: Project, *names: str) -> None:
    for name in names:
        assert (project.root / name).read_text(encoding="utf-8") == "old\n", name


def _vault_rows(project: Project) -> int:
    path = project.root / "vault.db"
    if not path.exists() or not path.stat().st_size:
        return 0
    with contextlib.closing(sqlite3.connect(path)) as vault:
        tables = vault.execute("select name from sqlite_master where name = 'token_map'")
        if tables.fetchone() is None:
            return 0
        return int(vault.execute("select count(*) from token_map").fetchone()[0])


def _finish(cli, args: list[str]) -> None:
    running = cli(args)
    assert running.wait() == 0, running.err


def _stopped(running, signum: int, code: int) -> None:
    running.held("lost")
    running.signal(signum)
    assert running.wait() == code, running.err
    assert '"status": "ok"' not in running.out
    assert "OK " not in running.out


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("hold", [ENGINE, BEFORE_VAULT, WRITER], ids=["engine", "vault", "writer"])
@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_run_commits_no_vault_and_keeps_old_outputs(
    project, cli, flags, hold, signum, code
) -> None:
    _pipeline(project, "v.yaml", "strategy: hash, namespace: n, vault: true")
    _old(project, "o/t.csv")
    args = ["run", "v.yaml", "--vault", "vault.db", "--out-dir", "o", *flags]
    running = cli(args, [hold])

    _stopped(running, signum, code)

    # A fixed folder commits the vault before it writes, so only a stop before that leaves none.
    if hold is not WRITER:
        assert not (project.root / "vault.db").exists()
    _kept(project, "o/t.csv")
    assert project.scratch() == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("hold", [ENGINE, WRITER], ids=["engine", "writer"])
@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_tokenize_commits_no_vault_and_keeps_old_outputs(
    project, cli, flags, hold, signum, code
) -> None:
    _pipeline(project, "v.yaml", "strategy: tokenize, namespace: n")
    _old(project, "o/t.csv")
    running = cli(["tokenize", "v.yaml", "--vault", "vault.db", "--out-dir", "o", *flags], [hold])

    _stopped(running, signum, code)

    if hold is ENGINE:  # the vault is committed before the tables are written
        assert _vault_rows(project) == 0
    _kept(project, "o/t.csv")


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("command", ["unmask", "detokenize"])
def test_recovering_keeps_the_old_output(project, cli, command, signum, code) -> None:
    (project.root / "digits.csv").write_text("a\n770000001\n770000002\n", encoding="utf-8")
    if command == "unmask":
        _pipeline(
            project,
            "f.yaml",
            "strategy: fpe, namespace: n, provider_config: {charset: digits}",
            "digits.csv",
        )
        _finish(cli, ["run", "f.yaml", "--out-dir", "masked"])
        args = ["unmask", "f.yaml", "masked/t.csv", "-o", "back.csv", "--json"]
    else:
        _pipeline(project, "f.yaml", "strategy: tokenize, namespace: n", "digits.csv")
        _finish(cli, ["tokenize", "f.yaml", "--vault", "vault.db", "--out-dir", "masked"])
        args = ["detokenize", "f.yaml", "masked/t.csv", "--vault", "vault.db", "-o", "back.csv"]
    _old(project, "back.csv")
    running = cli(args, [STAGING])

    _stopped(running, signum, code)

    _kept(project, "back.csv")


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize(
    ("args", "outputs"),
    [
        (["fit", "data.csv", "-o", "snapshot.json"], ["snapshot.json"]),
        (["init", "made", "--source", "data.csv", "--has-header", "--json"], []),
        (
            ["init", "made", "--preset", "generate", "--source", "data.csv", "--json"],
            [],
        ),
    ],
    ids=["fit", "init", "init-generate"],
)
def test_fit_and_init_write_nothing(project, cli, args, outputs, signum, code) -> None:
    _old(project, *outputs)
    before = project.files()
    running = cli(args, [BATCH if "generate" in args else STAGING])

    _stopped(running, signum, code)

    _kept(project, *outputs)
    assert project.files() == before
    assert list(project.root.glob("pipelines/made*/*")) == []


@pytest.mark.parametrize(("signum", "code"), STOPS)
@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_a_subset_the_engine_published_is_not_reported_as_success(
    project, cli, flags, signum, code
) -> None:
    """The engine publishes inside one call, so a lost interrupt there cannot take it back."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq.write_table(pa.table({"id": [f"k{i}" for i in range(20)]}), project.root / "p.parquet")
    (project.root / "s.yaml").write_text(
        "version: 2\n"
        "global_settings: {seed: 1}\n"
        "sources: {p: {type: file, format: parquet, path: p.parquet}}\n"
        "tables: [{name: p, columns: [{name: id, strategy: passthrough}]}]\n"
        "subset: {seeds: [{table: p, mode: sample, key_columns: [id], count: 5}]}\n"
        "targets: {p: {type: file, format: csv, path: p.csv}}\n",
        encoding="utf-8",
    )
    hold = {"target": "decoy_engine.subset:run_subset", "label": "lost", "swallow": "return"}
    running = cli(["subset", "s.yaml", "-o", "cut", *flags], [hold])

    _stopped(running, signum, code)

    assert running.out.strip() == ""


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_the_evidence_follows_outputs_delivered_before_the_stop(project, cli, signum, code) -> None:
    _old(project, "evidence.json")
    hold = {"target": "decoy.cli.run._evidence:_replace", "when": "before", "label": "evidence"}
    running = cli(["run", "p", "--evidence-out", "evidence.json"], [hold])
    running.held("evidence")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert list((project.root / "out").rglob("p.csv"))  # delivered before the stop
    assert (project.root / "evidence.json").read_text(encoding="utf-8").startswith("{")
