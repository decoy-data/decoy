"""`decoy unmask --vault` gives values back only when vault, file and pipeline are of one run.

Each case runs the real commands in a project. Run `a` and run `b` share the pipeline and the
secret and hold different data, so a value of the other run is easy to see.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.io import Pair, VaultOrigin, vault_origin
from tests.csv_sources import csv_source

runner = CliRunner()
SECRET = "ab" * 32
NAMES = {"a": ["alice", "bob"], "b": ["carol", "dave"]}
PIPELINE = "pipelines/p/pipeline.yaml"
NOT_VERIFIED = "not verified"


def _file_target(name: str) -> dict[str, str]:
    return {"type": "file", "format": "csv", "path": f"{name}.masked.csv"}


def _column(name: str, strategy: str, **more: object) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, "namespace": name, "vault": True, **more}


def _config(tables: dict[str, list[dict[str, Any]]], **more: object) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {n: csv_source(f"{n}.csv") for n in tables},
        "tables": [{"name": n, "columns": c} for n, c in tables.items()],
        "targets": {n: _file_target(n) for n in tables},
        **more,
    }


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
        (root / "pipelines" / "p").mkdir(parents=True)

    def configure(self, config: dict[str, Any]) -> None:
        (self.root / PIPELINE).write_text(yaml.safe_dump(config, sort_keys=False), "utf-8")

    def data(self, table: str, **columns: list[str]) -> None:
        pd.DataFrame(columns).to_csv(self.root / "pipelines" / "p" / f"{table}.csv", index=False)

    def run(self, vault: str | None, *extra: str) -> Path:
        """Mask, and return the run folder (or the `--out-dir` folder)."""
        flags = [] if vault is None else ["--vault", vault]
        result = runner.invoke(app, ["run", PIPELINE, *flags, *extra])
        assert result.exit_code == 0, result.output
        if "--out-dir" in extra:
            return self.root / extra[extra.index("--out-dir") + 1]
        out = self.root / "out" / "p"
        return out / (out / "LATEST").read_text("utf-8").strip()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DECOY_MASK_SECRET", SECRET)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    return Project(root)


def _people(project: Project, column: dict[str, Any] | None = None) -> None:
    project.configure(_config({"people": [column or _column("name", "redact")]}))


def _one_run(project: Project, run: str, *extra: str) -> Path:
    """A one-row table: every `redact` run writes the same bytes."""
    project.data("people", name=NAMES[run][:1])
    return project.run(f"{run}.vault", *extra)


def _unmask(
    project: Project, masked: Path, vault: str, *flags: str, table: str | None = None
) -> Result:
    out = project.root / "recovered.csv"
    chosen = [] if table is None else ["--table", table]
    return runner.invoke(
        app,
        ["unmask", PIPELINE, str(masked), "--vault", vault, "-o", str(out), *chosen, *flags],
    )


def _recovered(project: Project, column: str = "name") -> list[str]:
    frame = pd.read_csv(project.root / "recovered.csv", dtype=str, keep_default_na=False)
    return list(frame[column])


def _refused(project: Project, result: Result, code: str) -> dict[str, Any]:
    assert result.exit_code == 1, result.output
    assert not (project.root / "recovered.csv").exists()
    for value in [*NAMES["a"], *NAMES["b"]]:
        assert value not in result.output
    document = json.loads(result.stdout)
    assert document["code"] == code
    return document


def _proven(project: Project, result: Result) -> dict[str, Any]:
    assert result.exit_code == 0, result.output
    assert NOT_VERIFIED not in result.output
    document = json.loads(result.stdout)
    assert document["vault_origin"] == "proven"
    return document


def _stated(project: Project, result: Result, origin: str = "stated") -> dict[str, Any]:
    assert result.exit_code == 0, result.output
    assert NOT_VERIFIED in result.stderr
    document = json.loads(result.stdout)
    assert document["vault_origin"] == origin
    assert "vault_reversed_unverified" in [c["status"] for c in document["columns"]]
    return document


def test_the_own_vault_in_the_run_folder_is_proven(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    document = _proven(project, _unmask(project, folder / "people.masked.csv", "a.vault", "--json"))
    (column,) = document["columns"]
    assert (column["status"], column["restored"], column["left_masked"]) == ("vault_reversed", 1, 0)
    assert _recovered(project) == ["alice"]


def test_the_record_holds_the_digest_of_the_pipeline_file(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    record = json.loads((folder / "_decoy_publication.json").read_bytes())
    digest = hashlib.sha256((project.root / PIPELINE).read_bytes()).hexdigest()
    assert record["pipeline_sha256"] == digest


def test_the_counts_are_shown_per_column(project: Project) -> None:
    _people(project)
    project.data("people", name=NAMES["a"])  # two names, one masked text
    folder = project.run("a.vault")
    result = _unmask(project, folder / "people.masked.csv", "a.vault")
    assert result.exit_code == 0, result.output
    assert "name: 0 value(s) restored, 2 left masked." in result.output


def test_a_masked_text_that_reads_as_empty_is_looked_up(project: Project) -> None:
    _people(project, _column("name", "redact", provider_config={"redact_with": "NA"}))
    folder = _one_run(project, "a")
    _proven(project, _unmask(project, folder / "people.masked.csv", "a.vault", "--json"))
    assert _recovered(project) == ["alice"]


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_the_vault_of_another_run_of_the_pipeline_is_refused(
    project: Project, flag: list[str]
) -> None:
    _people(project)
    _one_run(project, "a")
    folder = _one_run(project, "b")
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", *flag)
    _refused(project, result, "vault_origin_mismatch")


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_the_vault_of_another_pipeline_is_refused(project: Project, flag: list[str]) -> None:
    _people(project, _column("name", "redact", provider_config={"redact_with": "X"}))
    _one_run(project, "a")
    _people(project)
    folder = _one_run(project, "b")
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", *flag)
    _refused(project, result, "vault_origin_mismatch")


def test_a_run_without_a_vault_takes_none(project: Project) -> None:
    _people(project)
    _one_run(project, "a")
    project.data("people", name=NAMES["b"][:1])
    folder = project.run(None)
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", "--same-run")
    _refused(project, result, "vault_origin_mismatch")


def _no_proof(project: Project, masked: Path, vault: str) -> None:
    """Refused without the flag, naming the column; with it, the values marked not verified."""
    document = _refused(project, _unmask(project, masked, vault, "--json"), "vault_origin_unproven")
    assert document["columns"] == ["people.name"]
    assert "--same-run" in document["hint"]
    _stated(project, _unmask(project, masked, vault, "--json", "--same-run"))


def test_a_copy_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    copy = project.root / "copy.csv"
    shutil.copy(folder / "people.masked.csv", copy)
    _no_proof(project, copy, "a.vault")


def test_a_moved_run_folder_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    moved = shutil.move(str(folder), str(project.root / "kept"))
    _no_proof(project, Path(moved) / "people.masked.csv", "a.vault")


def test_an_edited_output_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    masked = folder / "people.masked.csv"
    masked.chmod(0o600)
    masked.write_text(masked.read_text("utf-8") + "REDACTED\n", "utf-8")
    _no_proof(project, masked, "a.vault")


def test_a_changed_pipeline_file_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    path = project.root / PIPELINE
    path.write_text(path.read_text("utf-8") + "# edited\n", "utf-8")
    _no_proof(project, folder / "people.masked.csv", "a.vault")


def test_an_out_dir_file_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a", "--out-dir", "flat")
    _no_proof(project, folder / "people.masked.csv", "a.vault")


@pytest.mark.parametrize("change", ["missing", "broken", "v1"])
def test_a_record_that_proves_nothing(project: Project, change: str) -> None:
    _people(project)
    folder = _one_run(project, "a")
    record = folder / "_decoy_publication.json"
    record.chmod(0o600)
    if change == "missing":
        record.unlink()
    elif change == "broken":
        record.write_text("{", "utf-8")
    else:
        _as_v1(record)
    _no_proof(project, folder / "people.masked.csv", "a.vault")


def _as_v1(record: Path) -> None:
    """The record an engine without the pipeline digest writes."""
    document = json.loads(record.read_bytes())
    document.pop("pipeline_sha256")
    document["schema"] = "decoy-publication/v1"
    record.write_bytes(
        json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    )


def test_a_v1_record_still_refuses_another_vault(project: Project) -> None:
    _people(project)
    _one_run(project, "a")
    folder = _one_run(project, "b")
    record = folder / "_decoy_publication.json"
    record.chmod(0o600)
    _as_v1(record)
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", "--same-run")
    _refused(project, result, "vault_origin_mismatch")


def _two_tables(project: Project) -> Path:
    project.configure(
        _config(
            {
                "people": [_column("name", "redact")],
                "staff": [{**_column("name", "redact"), "namespace": "staff"}],
            }
        )
    )
    project.data("people", name=NAMES["a"][:1])
    project.data("staff", name=NAMES["b"][:1])
    return project.run("a.vault")


def test_each_of_two_tables_is_proven_as_itself(project: Project) -> None:
    folder = _two_tables(project)
    for table, name in (("people", NAMES["a"][0]), ("staff", NAMES["b"][0])):
        masked = folder / f"{table}.masked.csv"
        _proven(project, _unmask(project, masked, "a.vault", "--json", table=table))
        assert _recovered(project) == [name]


def test_the_file_of_another_table_is_refused(project: Project) -> None:
    folder = _two_tables(project)
    result = _unmask(
        project,
        folder / "people.masked.csv",
        "a.vault",
        "--json",
        "--same-run",
        table="staff",
    )
    _refused(project, result, "vault_origin_mismatch")


def _keyed(project: Project, strategy: str) -> Path:
    config = _config(
        {
            "people": [_column("name", strategy)],
            "orders": [{"name": "name", "strategy": "from_parent", "namespace": "name"}],
        },
        relationships=[
            {
                "parent": {"table": "people", "columns": ["name"]},
                "children": [{"table": "orders", "columns": ["name"]}],
                "orphan_policy": "fail",
                "namespace": "name",
            }
        ],
    )
    config["tables"][1]["columns"][0]["vault"] = True
    project.configure(config)
    project.data("people", name=NAMES["a"])
    project.data("orders", name=NAMES["a"][::-1])
    return project.run("a.vault")


@pytest.mark.parametrize("table", ["people", "orders"])
def test_a_foreign_key_is_proven_in_the_run_folder(project: Project, table: str) -> None:
    folder = _keyed(project, "hash")
    masked = folder / f"{table}.masked.csv"
    _proven(project, _unmask(project, masked, "a.vault", "--json", table=table))
    assert sorted(_recovered(project)) == NAMES["a"]


@pytest.mark.parametrize("table", ["people", "orders"])
def test_a_full_hash_key_comes_back_from_a_copy_as_not_verified(
    project: Project, table: str
) -> None:
    folder = _keyed(project, "hash")
    copy = project.root / "copy.csv"
    shutil.copy(folder / f"{table}.masked.csv", copy)
    result = _unmask(project, copy, "a.vault", "--json", table=table)
    _stated(project, result, origin="not_proven")
    assert sorted(_recovered(project)) == NAMES["a"]


def test_the_mark_shows_with_quiet(project: Project) -> None:
    _people(project, _column("name", "hash"))
    folder = _one_run(project, "a")
    copy = project.root / "copy.csv"
    shutil.copy(folder / "people.masked.csv", copy)
    result = _unmask(project, copy, "a.vault", "--quiet")
    assert result.exit_code == 0, result.output
    assert result.stdout == ""
    assert NOT_VERIFIED in result.stderr


def test_the_terminal_says_what_to_do(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    copy = project.root / "copy.csv"
    shutil.copy(folder / "people.masked.csv", copy)
    result = _unmask(project, copy, "a.vault")
    assert result.exit_code == 1
    assert "people.name" in result.stderr
    assert "--same-run" in result.stderr
    assert "No output written" in result.stderr


def test_an_existing_output_is_left_alone(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    copy = project.root / "copy.csv"
    shutil.copy(folder / "people.masked.csv", copy)
    (project.root / "recovered.csv").write_text("kept\n", "utf-8")
    assert _unmask(project, copy, "a.vault").exit_code == 1
    assert (project.root / "recovered.csv").read_text("utf-8") == "kept\n"


def test_same_run_needs_a_vault(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    result = runner.invoke(
        app, ["unmask", PIPELINE, str(folder / "people.masked.csv"), "--same-run"]
    )
    assert result.exit_code == 2, result.output


def _second_pipeline(project: Project) -> Path:
    """A second pipeline `q` of the project with the config of `p` and data of its own."""
    folder = project.root / "pipelines" / "q"
    folder.mkdir()
    shutil.copy(project.root / PIPELINE, folder / "pipeline.yaml")
    pd.DataFrame({"name": NAMES["b"][:1]}).to_csv(folder / "people.csv", index=False)
    result = runner.invoke(app, ["run", "pipelines/q/pipeline.yaml", "--vault", "q.vault"])
    assert result.exit_code == 0, result.output
    out = project.root / "out" / "q"
    return out / (out / "LATEST").read_text("utf-8").strip()


@pytest.mark.parametrize("vault", ["a.vault", "q.vault"])
@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_a_file_of_another_pipeline_of_the_project_is_refused(
    project: Project, vault: str, flag: list[str]
) -> None:
    _people(project)
    folder = _one_run(project, "a")
    _second_pipeline(project)
    out = project.root / "recovered.csv"
    result = runner.invoke(
        app,
        [
            *("unmask", "pipelines/q/pipeline.yaml", str(folder / "people.masked.csv")),
            *("--vault", vault, "-o", str(out), "--json", *flag),
        ],
    )
    _refused(project, result, "vault_origin_mismatch")


def test_a_moved_run_folder_still_refuses_another_vault(project: Project) -> None:
    _people(project)
    _one_run(project, "a")
    moved = project.root / "moved"
    _one_run(project, "b").rename(moved)
    result = _unmask(project, moved / "people.masked.csv", "a.vault", "--json", "--same-run")
    _refused(project, result, "vault_origin_mismatch")


def test_a_table_file_linked_to_another_table_is_refused(project: Project) -> None:
    folder = _two_tables(project)
    people = folder / "people.masked.csv"
    people.unlink()
    people.symlink_to("staff.masked.csv")
    result = _unmask(project, people, "a.vault", "--json", table="people")
    _refused(project, result, "vault_origin_mismatch")


def test_a_pointer_that_moves_during_the_read_reads_one_run(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli import unmask as command

    _people(project)
    first = _one_run(project, "a")
    project.data("people", name=NAMES["b"])
    second = project.run("b.vault")
    pointer = project.root / "out" / "p" / "here"
    pointer.symlink_to(first.name)
    read = command.read_file

    def advance_then_read(*args: object, **kwargs: object) -> object:
        pointer.unlink()
        pointer.symlink_to(second.name)
        return read(*args, **kwargs)

    monkeypatch.setattr(command, "read_file", advance_then_read)
    _proven(project, _unmask(project, pointer / "people.masked.csv", "a.vault", "--json"))
    assert _recovered(project) == ["alice"]


@pytest.mark.parametrize("changed", ["vault", "table"])
@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_a_file_that_changes_during_the_read_writes_nothing(
    project: Project, monkeypatch: pytest.MonkeyPatch, changed: str, flag: list[str]
) -> None:
    import decoy_engine

    _people(project)
    _one_run(project, "b")
    folder = _one_run(project, "a")
    real = decoy_engine.unmask_pipeline

    def change_then_unmask(*args: object, **kwargs: object) -> object:
        if changed == "vault":
            shutil.copy(project.root / "b.vault", project.root / "a.vault")
        else:
            (folder / "people.masked.csv").write_text("name\nother\n", "utf-8")
        return real(*args, **kwargs)

    monkeypatch.setattr(decoy_engine, "unmask_pipeline", change_then_unmask)
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", *flag)
    _refused(project, result, "vault_origin_mismatch")


@pytest.mark.parametrize("flags", [["--json"], ["--quiet"]], ids=["json", "quiet"])
def test_same_run_changes_nothing_where_the_pair_is_proven(
    project: Project, flags: list[str]
) -> None:
    _people(project)
    folder = _one_run(project, "a")
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--same-run", *flags)
    assert result.exit_code == 0, result.output
    assert NOT_VERIFIED not in result.output
    if flags == ["--json"]:
        _proven(project, result)
    assert _recovered(project) == ["alice"]


def test_an_edited_vault_is_refused_as_a_mismatch_and_as_tampered_by_the_report(
    project: Project,
) -> None:
    _people(project)
    folder = _one_run(project, "a")
    vault = project.root / "a.vault"
    held = bytearray(vault.read_bytes())
    held[-1] ^= 1
    vault.write_bytes(held)
    result = _unmask(project, folder / "people.masked.csv", "a.vault", "--json", "--same-run")
    _refused(project, result, "vault_origin_mismatch")
    report = runner.invoke(app, ["report", "vault", "a.vault", "--config", PIPELINE, "--json"])
    assert report.exit_code == 3, report.output
    assert json.loads(report.stdout)["code"] == "vault_tampered"


def test_a_converted_member_is_proven_after_a_fresh_run(project: Project) -> None:
    _people(project)
    _one_run(project, "a")
    old = project.root / PIPELINE
    new = old.with_suffix(".decoy")
    converted = runner.invoke(app, ["convert", PIPELINE, "-o", str(new)])
    assert converted.exit_code == 0, converted.output
    old.unlink()
    member = "pipelines/p/pipeline.decoy"
    ran = runner.invoke(app, ["run", member, "--vault", "new.vault"])
    assert ran.exit_code == 0, ran.output
    out = project.root / "out" / "p"
    masked = out / (out / "LATEST").read_text("utf-8").strip() / "people.masked.csv"
    args = ["unmask", member, str(masked), "--vault", "new.vault", "--json"]
    _proven(project, runner.invoke(app, [*args, "-o", str(project.root / "recovered.csv")]))


def test_an_out_folder_that_is_a_link_inside_the_project_is_proven(project: Project) -> None:
    (project.root / "storage" / "results").mkdir(parents=True)
    (project.root / "out").symlink_to(Path("storage") / "results")
    _people(project)
    folder = _one_run(project, "a")
    _proven(project, _unmask(project, folder / "people.masked.csv", "a.vault", "--json"))


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_a_second_pipeline_that_takes_a_member_name_is_refused(
    project: Project, flag: list[str]
) -> None:
    _people(project)
    folder = _one_run(project, "a")
    config = yaml.safe_load((project.root / PIPELINE).read_text("utf-8"))
    (project.root / "other.yaml").write_text(yaml.safe_dump({**config, "name": "p"}), "utf-8")
    out = project.root / "recovered.csv"
    result = runner.invoke(
        app,
        [
            *("unmask", "other.yaml", str(folder / "people.masked.csv")),
            *("--vault", "a.vault", "-o", str(out), "--json", *flag),
        ],
    )
    _refused(project, result, "layout.pipeline_name_collision")


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_the_file_of_another_table_is_refused_before_the_link_question(
    project: Project, flag: list[str]
) -> None:
    folder = _two_tables(project)
    people = folder / "people.masked.csv"
    archived = project.root / "archived.csv"
    people.rename(archived)
    people.symlink_to(archived)
    (project.root / "recovered.csv").write_text("kept\\n", "utf-8")
    result = _unmask(
        project, folder / "staff.masked.csv", "a.vault", "--json", *flag, table="people"
    )
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "vault_origin_mismatch"
    assert (project.root / "recovered.csv").read_text("utf-8") == "kept\\n"


def test_a_link_to_the_published_file_has_no_proof(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    link = project.root / "latest.csv"
    link.symlink_to(folder / "people.masked.csv")
    _no_proof(project, link, "a.vault")


def test_the_suffix_of_the_name_given_decides_the_format(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    stored = project.root / "blob"
    pd.read_csv(folder / "people.masked.csv", dtype=str).to_parquet(stored)
    link = project.root / "incoming.parquet"
    link.symlink_to(stored)
    _stated(project, _unmask(project, link, "a.vault", "--json", "--same-run"), origin="stated")


def test_a_record_copied_below_the_run_folder_proves_nothing(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    below = folder / "below"
    below.mkdir()
    for name in ("people.masked.csv", "_decoy_publication.json"):
        shutil.copy(folder / name, below / name)
    _no_proof(project, below / "people.masked.csv", "a.vault")


def test_a_linked_table_file_does_not_take_the_file_of_the_table_it_points_at(
    project: Project,
) -> None:
    folder = _two_tables(project)
    people = folder / "people.masked.csv"
    people.unlink()
    people.symlink_to("staff.masked.csv")
    masked = folder / "staff.masked.csv"
    _proven(project, _unmask(project, masked, "a.vault", "--json", table="staff"))


def test_the_proof_needs_the_file_at_the_target_of_the_table(project: Project) -> None:
    _people(project)
    folder = _one_run(project, "a")
    pair = Pair.of(folder / "people.masked.csv", project.root / "a.vault")

    def judged(path: str) -> VaultOrigin:
        return vault_origin(
            pair,
            pipeline_sha256=hashlib.sha256((project.root / PIPELINE).read_bytes()).hexdigest(),
            targets={"people": _file_target("people") | {"path": path}},
            table="people",
            pipeline=(project.root, PIPELINE),
        )

    assert judged("people.masked.csv") is VaultOrigin.PROVEN
    assert judged("elsewhere.csv") is VaultOrigin.UNPROVEN


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_a_run_claimed_by_another_file_of_the_same_name_is_refused(
    project: Project, flag: list[str]
) -> None:
    folder = project.root / "pipelines" / "p"
    folder.rmdir()
    config = {**_config({"people": [_column("name", "redact")]}), "name": "p"}
    (project.root / "old.yaml").write_text(yaml.safe_dump(config), "utf-8")
    pd.DataFrame({"name": NAMES["a"][:1]}).to_csv(project.root / "people.csv", index=False)
    ran = runner.invoke(app, ["run", "old.yaml", "--vault", "a.vault"])
    assert ran.exit_code == 0, ran.output
    folder.mkdir()
    (project.root / PIPELINE).write_text(yaml.safe_dump(config), "utf-8")
    out = project.root / "out" / "p"
    masked = out / (out / "LATEST").read_text("utf-8").strip() / "people.masked.csv"
    (project.root / "recovered.csv").write_text("kept\n", "utf-8")
    result = _unmask(project, masked, "a.vault", "--json", *flag)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "vault_origin_mismatch"
    assert (project.root / "recovered.csv").read_text("utf-8") == "kept\n"


def _linked_pipeline_folder(project: Project) -> Path:
    """A run whose `out/p` is a link to `out/stored`."""
    (project.root / "out" / "stored").mkdir(parents=True)
    (project.root / "out" / "p").symlink_to("stored")
    _people(project)
    return _one_run(project, "a")


def test_a_pipeline_folder_that_is_a_link_is_proven(project: Project) -> None:
    folder = _linked_pipeline_folder(project)
    _proven(project, _unmask(project, folder / "people.masked.csv", "a.vault", "--json"))


@pytest.mark.parametrize("kind", ["integrity", "fidelity"])
def test_a_report_finds_the_run_folder_behind_a_linked_pipeline_folder(
    project: Project, kind: str
) -> None:
    folder = _linked_pipeline_folder(project)
    masked, source = str(folder / "people.masked.csv"), "pipelines/p/people.csv"
    args = [masked, "--source", source] if kind == "integrity" else [source, masked]
    result = runner.invoke(app, ["report", kind, *args])
    assert result.exit_code in (0, 4), result.output
    assert (folder / "reports" / f"{kind}.json").is_file()


@pytest.mark.parametrize("flag", [[], ["--same-run"]], ids=["plain", "same_run"])
def test_the_run_of_the_same_member_in_another_project_is_refused(
    project: Project, monkeypatch: pytest.MonkeyPatch, flag: list[str]
) -> None:
    _people(project)
    folder = _one_run(project, "a")
    copy = project.root.parent / "copy"
    shutil.copytree(project.root, copy, symlinks=True)
    monkeypatch.chdir(copy)
    other = Project.__new__(Project)
    other.root = copy
    result = _unmask(other, folder / "people.masked.csv", "a.vault", "--json", *flag)
    _refused(other, result, "vault_origin_mismatch")
