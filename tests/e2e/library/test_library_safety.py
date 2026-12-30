"""Export keeps off protected files, expired scratch goes, and fsck names what is damaged."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_OK
from tests.keyed_secret import secret_env

runner = CliRunner()
PAST = "2000-01-01T00:00:00Z"
PIPELINE = (
    "version: 2\n"
    "global_settings: {seed: 1, mask_secret_ref: 'env:QA_SECRET'}\n"
    "sources: {t: {type: file, format: csv, has_header: true, path: ../../data.csv}}\n"
    "tables: [{name: t, columns: [{name: a, strategy: redact, namespace: n, vault: true}]}]\n"
    "targets: {t: {type: file, format: csv, path: t.csv}}\n"
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("QA_SECRET", "s3" * 32)
    assert _decoy("project", "new", ".").exit_code == 0
    folder = tmp_path / "pipelines" / "p"
    folder.mkdir(parents=True)
    (folder / "pipeline.yaml").write_text(PIPELINE, encoding="utf-8")
    (tmp_path / "data.csv").write_text("a\nAAAAA\nAAA\nBBBBB\n", encoding="utf-8")
    return tmp_path


def _decoy(*args: str):
    return runner.invoke(app, ["--no-update-check", *args], env=secret_env())


def _run(*args: str):
    result = _decoy("run", "p", "--no-native", *args)
    assert result.exit_code == 0, result.output
    return result


# -- export ------------------------------------------------------------------------------------


def _latest(project: Path) -> Path:
    return project / "out" / "p" / "LATEST"


PROTECTED = {
    "vault": lambda p: p / "v.bin",
    "source": lambda p: p / "data.csv",
    "project-file": lambda p: p / "decoy.yaml",
    "pipeline": lambda p: p / "pipelines" / "p" / "pipeline.yaml",
    "latest": _latest,
    "ignore-file": lambda p: p / ".decoy" / ".gitignore",
}


@pytest.mark.parametrize("name", list(PROTECTED))
def test_export_refuses_a_protected_file(project: Path, name: str) -> None:
    _run("--vault", "v.bin")
    target = PROTECTED[name](project)
    before = target.read_bytes()

    result = _decoy("library", "export", "-o", str(target))

    assert result.exit_code != 0, result.output
    assert "layout.output_path_is_source" in result.output or "would replace" in result.output
    assert target.read_bytes() == before


def test_export_refuses_a_token_vault(project: Path) -> None:
    _run()
    path = project / "tokens.db"
    con = sqlite3.connect(path)
    con.execute("create table token_map (namespace text, plaintext text, token text)")
    con.commit()
    con.close()
    before = path.read_bytes()

    result = _decoy("library", "export", "-o", "tokens.db")

    assert result.exit_code != 0, result.output
    assert path.read_bytes() == before


def test_export_still_replaces_an_ordinary_file(project: Path) -> None:
    _run()
    (project / "old.jsonl").write_text("old", encoding="utf-8")

    result = _decoy("library", "export", "-o", "old.jsonl")

    assert result.exit_code == 0, result.output
    assert (project / "old.jsonl").read_text(encoding="utf-8") != "old"


# -- expired scratch ---------------------------------------------------------------------------


def _expire(project: Path, stamp: str = PAST) -> list[Path]:
    folders = sorted((project / ".decoy" / "scratch").iterdir())
    assert folders
    for folder in folders:
        (folder / "expires-at").write_text(stamp, encoding="ascii")
    return folders


LATER = {
    "sample": ("run", "p", "--no-native", "--sample", "2"),
    "detail": ("scan", "data.csv", "--has-header", "--output-detail"),
    "run": ("run", "p", "--no-native"),
}


@pytest.mark.parametrize("later", list(LATER))
@pytest.mark.parametrize("stamp", [PAST, PAST + "\n"], ids=["written", "with-newline"])
def test_the_next_command_removes_expired_scratch(project: Path, later: str, stamp: str) -> None:
    _run("--sample", "2")
    assert _decoy("scan", "data.csv", "--has-header", "--output-detail").exit_code == 0
    old = _expire(project, stamp)

    result = _decoy(*LATER[later])

    assert result.exit_code == 0, result.output
    assert [f for f in old if f.exists()] == []


def test_a_folder_in_use_is_not_removed(project: Path) -> None:
    from decoy.cli.library import open_library, resolve_project_root
    from decoy.cli.library._scratch import sweep_expired

    library = open_library(resolve_project_root(project).path)
    with library.scratch("sample", "busy", ttl=timedelta(0)) as held:
        assert sweep_expired(library) == []
        assert held.path.exists()
    assert sweep_expired(library) != []


def test_a_sweep_takes_a_bounded_number(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.cli.library import _scratch, open_library, resolve_project_root

    library = open_library(resolve_project_root(project).path)
    for n in range(3):
        with library.scratch("sample", f"n{n}", ttl=timedelta(hours=1)):
            pass
    _expire(project)
    monkeypatch.setattr(_scratch, "SWEEP_LIMIT", 2)

    assert len(_scratch.sweep_expired(library)) == 2
    assert len(_scratch.sweep_expired(library)) == 1


def _age(folder: Path, hours: int = 48) -> None:
    then = time.time() - hours * 3600
    for path in (*folder.rglob("*"), folder):
        os.utime(path, (then, then))


def _damage(stamp: Path, how: str) -> None:
    if how == "missing":
        stamp.unlink()
    elif how == "damaged":
        stamp.write_bytes(b"\x00 not a time")
    elif how == "unreadable":
        stamp.chmod(0)
    else:  # "read-only": the time reads, the lock cannot be taken
        stamp.write_text(PAST, encoding="ascii")
        stamp.chmod(0o400)


LOCK_FAULTS = ["missing", "damaged", "unreadable"]
owner_only = pytest.mark.skipif(
    os.name != "posix" or os.geteuid() == 0, reason="file modes that stop an open"
)


@owner_only
@pytest.mark.parametrize("how", [*LOCK_FAULTS, "read-only"])
def test_an_old_folder_whose_lock_file_is_broken_is_removed(project: Path, how: str) -> None:
    _run("--sample", "2")
    [folder] = sorted((project / ".decoy" / "scratch").iterdir())
    _damage(folder / "expires-at", how)
    _age(folder)

    _run()

    assert not folder.exists()


@owner_only
@pytest.mark.parametrize("how", LOCK_FAULTS)
def test_a_folder_of_unknown_age_is_kept_and_named(project: Path, how: str) -> None:
    _run("--sample", "2")
    [folder] = sorted((project / ".decoy" / "scratch").iterdir())
    _damage(folder / "expires-at", how)

    result = _run()

    assert folder.exists()
    assert " ".join(result.output.split()).count("expiry cannot be read") == 1, result.output
    checked = _fsck()
    assert checked.exit_code == EXIT_OK, checked.output
    assert f"warning scratch_kept scratch/{folder.name}" in checked.output


@owner_only
def test_one_broken_folder_does_not_stop_the_sweep(project: Path) -> None:
    _run("--sample", "2")
    _run("--sample", "2")
    first, second = sorted((project / ".decoy" / "scratch").iterdir())
    (first / "expires-at").chmod(0)
    (second / "expires-at").write_text(PAST, encoding="ascii")

    _run()

    assert first.exists() and not second.exists()


def test_a_folder_that_is_not_decoys_own_stays(project: Path) -> None:
    _run("--sample", "2")
    scratch = project / ".decoy" / "scratch"
    other = scratch / "mine"
    other.mkdir()
    (other / "keep.txt").write_text("x", encoding="utf-8")
    _age(other)

    _run()

    assert other.exists()


# -- fsck --------------------------------------------------------------------------------------


def _fsck(*args: str):
    return _decoy("library", "fsck", *args)


@pytest.mark.parametrize(
    "change",
    [
        "update records set status='failed'",
        "update records set pipeline='elsewhere'",
        "update records set created_at='2000-01-01T00:00:00Z'",
    ],
)
def test_fsck_names_an_altered_index(project: Path, change: str) -> None:
    _run()
    con = sqlite3.connect(project / ".decoy" / "library" / "index.sqlite")
    con.execute(change)
    con.commit()
    con.close()

    result = _fsck()

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "index_stale" in result.output
    assert _fsck("--repair").exit_code == EXIT_OK


def test_fsck_accepts_a_record_checked_out_with_other_line_ends(project: Path) -> None:
    _run()
    record = next((project / ".decoy" / "library" / "objects").rglob("*.json"))
    record.write_bytes(record.read_bytes() + b"\r\n")

    assert _fsck().exit_code == EXIT_OK


def test_fsck_names_a_decoy_that_is_a_file(project: Path) -> None:
    shutil.rmtree(project / ".decoy", ignore_errors=True)
    (project / ".decoy").write_text("x", encoding="utf-8")

    result = _fsck()

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "path_linked" in result.output


@pytest.mark.parametrize("ref", ["evidence/keep", "evidence/scope/name/deeper"])
def test_fsck_names_a_folder_where_a_ref_belongs(project: Path, ref: str) -> None:
    _run()
    (project / ".decoy" / "library" / "refs" / ref).mkdir(parents=True)

    result = _fsck()

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "ref_unreadable" in result.output


def test_a_scope_that_repair_emptied_is_no_finding(project: Path) -> None:
    _run()
    scope = project / ".decoy" / "library" / "refs" / "evidence" / "p"
    scope.mkdir(parents=True)
    (scope / "gone").write_text("sha256:" + "0" * 64 + "\n", encoding="ascii")

    result = _fsck("--repair")

    assert result.exit_code == EXIT_OK, result.output
    assert not scope.exists()


@pytest.mark.parametrize("content", [b"zzz", b"{}", b"", b'{"layout":"2"}', b'{"layout":0}'])
def test_a_damaged_layout_is_damaged_not_newer(project: Path, content: bytes) -> None:
    _run()
    (project / ".decoy" / "library" / "LAYOUT").write_bytes(content)

    result = _fsck("--repair")

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "layout_damaged" in result.output and "newer" not in result.output
    again = _run()
    assert "library_layout_damaged" in again.output


@pytest.mark.parametrize("target", ["record", "layout"])
def test_a_deeply_nested_file_ends_in_a_finding(project: Path, target: str) -> None:
    _run()
    library = project / ".decoy" / "library"
    path = library / "LAYOUT" if target == "layout" else next((library / "objects").rglob("*.json"))
    path.write_text("[" * 200000 + "]" * 200000, encoding="ascii")

    result = _fsck("--repair")

    assert "RecursionError" not in result.output and "internal error" not in result.output
    assert result.exit_code == (EXIT_FINDINGS if target == "layout" else EXIT_OK), result.output
    if target == "record":
        assert "object_quarantined" in result.output
