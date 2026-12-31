"""Export keeps off protected files, expired scratch goes, and fsck names what is damaged."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._private_file import advisory_lock_available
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


def _export(target: str | Path):
    return _decoy("library", "export", "-o", str(target))


PRESENT = {
    "vault": "v.bin",
    "source": "data.csv",
    "project-file": "decoy.yaml",
    "pipeline": "pipelines/p/pipeline.yaml",
    "latest": "out/p/LATEST",
    "ignore-file": ".decoy/.gitignore",
    "policy": ".decoy/library.yaml",
    "attributes": ".decoy/.gitattributes",
    "other-text": "notes.txt",
}


@pytest.mark.parametrize("name", list(PRESENT))
def test_export_replaces_nothing_but_an_export(project: Path, name: str) -> None:
    _run("--vault", "v.bin")
    target = project / PRESENT[name]
    if not target.exists():
        target.write_text("kept: true\n", encoding="utf-8")
    before = target.read_bytes()

    result = _export(target)

    assert result.exit_code != 0, result.output
    assert "export_destination_unsafe" in result.output
    assert target.read_bytes() == before


@pytest.mark.parametrize("make", ["new", "empty", "earlier-export"])
def test_export_writes_a_new_file_an_empty_one_and_an_earlier_export(
    project: Path, make: str
) -> None:
    _run()
    target = project / "e.jsonl"
    if make == "empty":
        target.write_bytes(b"")
    if make == "earlier-export":
        assert _export(target).exit_code == 0

    result = _export(target)

    assert result.exit_code == 0, result.output
    assert b'"type":"header"' in target.read_bytes().splitlines()[0]
    assert target.stat().st_mode & 0o777 == 0o600 or os.name != "posix"


def test_export_of_a_project_with_two_pipeline_files_still_writes_a_new_file(
    project: Path,
) -> None:
    _run()
    (project / "pipelines" / "p" / "pipeline.decoy").write_text("x", encoding="utf-8")

    assert _export("new.jsonl").exit_code == 0


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="file modes that stop an open")
def test_export_refuses_a_file_it_cannot_read(project: Path) -> None:
    _run()
    target = project / "locked.bin"
    target.write_bytes(b"keep")
    target.chmod(0)

    result = _export(target)

    target.chmod(0o600)
    assert result.exit_code != 0, result.output
    assert target.read_bytes() == b"keep"


@pytest.mark.skipif(os.name != "posix", reason="named pipes")
def test_export_sends_nothing_into_a_named_pipe(project: Path) -> None:
    _run()
    pipe = project / "pipe"
    os.mkfifo(pipe)
    reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
    try:
        result = _export(pipe)

        assert result.exit_code != 0, result.output
        assert os.read(reader, 1) == b""
    finally:
        os.close(reader)


@pytest.mark.parametrize("change", ["notes-added", "record-gone", "line-altered"])
def test_export_replaces_only_a_whole_export(project: Path, change: str) -> None:
    _run()
    target = project / "e.jsonl"
    assert _export(target).exit_code == 0
    lines = target.read_bytes().splitlines(keepends=True)
    if change == "notes-added":
        lines.append(b"my notes\n")
    elif change == "record-gone":
        lines.pop()
    else:
        lines[-1] = lines[-1].replace(b'"created_at":"2', b'"created_at":"1')
    target.write_bytes(b"".join(lines))
    before = target.read_bytes()

    result = _export(target)

    assert result.exit_code != 0, result.output
    assert target.read_bytes() == before


def test_an_export_larger_than_one_read_is_replaced(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One `read` of the system ends at about 2 GB; here it ends at 100 bytes."""
    _run()
    target = project / "e.jsonl"
    assert _export(target).exit_code == 0
    real, earlier = os.read, target.stat().st_ino

    def short(fd: int, size: int) -> bytes:  # only the earlier export reads short
        return real(fd, min(size, 100) if os.fstat(fd).st_ino == earlier else size)

    monkeypatch.setattr(os, "read", short)

    result = _export(target)

    assert result.exit_code == 0, result.output


def test_export_creates_a_new_file_once(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.cli.library import _fs

    _run()
    target = project / "e.jsonl"
    real = _fs.write_local_target

    def appears_meanwhile(path, *args):
        target.write_bytes(b"somebody else's file")
        return real(path, *args)

    monkeypatch.setattr(_fs, "write_local_target", appears_meanwhile)

    result = _export(target)

    assert result.exit_code != 0, result.output
    assert target.read_bytes() == b"somebody else's file"


def test_export_looks_again_when_it_publishes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.library import _fs

    _run()
    target = project / "e.jsonl"
    assert _export(target).exit_code == 0
    real = _fs.replaceable_export
    seen: list[int] = []

    def changes_after_the_first_look(path):
        verdict = real(path)
        if not seen:
            target.write_bytes(b"somebody else's file")
        seen.append(1)
        return verdict

    monkeypatch.setattr(_fs, "replaceable_export", changes_after_the_first_look)

    result = _export(target)

    assert result.exit_code != 0, result.output
    assert target.read_bytes() == b"somebody else's file"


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


@pytest.mark.skipif(not advisory_lock_available(), reason="needs the advisory lock")
def test_a_folder_in_use_is_not_removed(project: Path) -> None:
    from decoy.cli.library import open_library, resolve_project_root
    from decoy.cli.library._scratch import sweep_expired

    library = open_library(resolve_project_root(project).path)
    with library.scratch("sample", str(uuid.uuid4()), ttl=timedelta(0)) as held:
        assert sweep_expired(library) == []
        assert held.path.exists()
    assert sweep_expired(library) != []


def test_a_sweep_takes_a_bounded_number(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.cli.library import _scratch, open_library, resolve_project_root

    library = open_library(resolve_project_root(project).path)
    for _ in range(3):
        with library.scratch("sample", str(uuid.uuid4()), ttl=timedelta(hours=1)):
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


def test_a_folder_that_is_not_decoys_allocation_stays_though_its_time_is_past(
    project: Path,
) -> None:
    _run("--sample", "2")
    other = project / ".decoy" / "scratch" / "mine"
    other.mkdir()
    (other / "expires-at").write_text(PAST + "\n", encoding="ascii")

    _run()

    assert other.exists()


def test_a_deadline_further_away_than_the_limit_is_a_broken_one(project: Path) -> None:
    _run("--sample", "2")
    [folder] = sorted((project / ".decoy" / "scratch").iterdir())
    (folder / "expires-at").write_text("2999-01-01T00:00:00Z", encoding="ascii")
    _age(folder)

    _run()

    assert not folder.exists()


def test_a_folder_that_cannot_be_deleted_is_kept_named_and_does_not_block_the_rest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.library import _scratch, open_library, resolve_project_root

    library = open_library(resolve_project_root(project).path)
    for _ in range(3):
        with library.scratch("sample", str(uuid.uuid4()), ttl=timedelta(hours=1)):
            pass
    first, *rest = _expire(project)
    real = _scratch.delete_tree

    def held_open(root, folder):
        if folder == first:
            (first / "expires-at").unlink()  # the rows stay, the deadline went
            return _scratch.DeleteReport(1, ("rows.csv",))
        return real(root, folder)

    monkeypatch.setattr(_scratch, "delete_tree", held_open)
    monkeypatch.setattr(_scratch, "SWEEP_LIMIT", 2)

    removed = _scratch.sweep_expired(library)

    assert sorted(removed) == sorted(f.name for f in rest)
    assert first.exists() and (first / "expires-at").is_file()


@pytest.mark.skipif(not advisory_lock_available(), reason="needs the advisory lock")
def test_scan_detail_holds_its_folder_until_the_file_is_published(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.library import _scratch

    looked: list[tuple[int | None, bool]] = []
    real = _scratch.ScratchAllocation.write

    def write(self, name, data):
        if name == "scan-detail.json":
            looked.append(_scratch._claim(self.path))
        return real(self, name, data)

    monkeypatch.setattr(_scratch.ScratchAllocation, "write", write)

    assert _decoy("scan", "data.csv", "--has-header", "--output-detail").exit_code == 0

    assert looked == [(None, True)]  # busy: the scan holds it
    [folder] = sorted((project / ".decoy" / "scratch").iterdir())
    held, busy = _scratch._claim(folder)
    assert not busy  # and lets go once the file is there
    os.close(held)


@pytest.mark.skipif(not advisory_lock_available(), reason="needs the advisory lock")
def test_a_folder_whose_lock_cannot_be_had_is_not_given_out(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.library import _scratch

    monkeypatch.setattr(_scratch, "_claim", lambda folder: (None, False))

    result = _decoy("run", "p", "--no-native", "--sample", "2")

    assert result.exit_code != 0, result.output
    assert "library_lock_unavailable" in result.output
    scratch = project / ".decoy" / "scratch"
    assert list(scratch.iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@pytest.mark.parametrize("flags", [(), ("--quiet",)], ids=["plain", "quiet"])
def test_fsck_is_clean_right_after_a_sample(project: Path, flags) -> None:
    before = os.umask(0o022)
    try:
        _run("--sample", "2", *flags)
    finally:
        os.umask(before)

    scratch = project / ".decoy" / "scratch"
    assert [p for p in scratch.rglob("*") if p.is_file() and p.stat().st_mode & 0o077] == []
    result = _fsck()
    assert result.exit_code == EXIT_OK, result.output


def _library(project: Path):
    from decoy.cli.library import open_library, resolve_project_root

    return open_library(resolve_project_root(project).path)


@pytest.mark.parametrize("name", ["busy", "0" * 32])
def test_a_kept_folder_needs_a_name_recovery_knows(project: Path, name: str) -> None:
    library = _library(project)
    before = sorted(str(p) for p in (project / ".decoy").rglob("*"))

    with pytest.raises(ValueError), library.scratch("sample", name, ttl=timedelta(hours=1)):
        pass

    assert sorted(str(p) for p in (project / ".decoy").rglob("*")) == before


@pytest.mark.parametrize("name", ["sample-" + "0" * 32, "mine-kept"])
def test_an_older_folder_with_another_name_stays_and_fsck_names_it(
    project: Path, name: str
) -> None:
    _run("--sample", "2")
    other = project / ".decoy" / "scratch" / name
    other.mkdir(mode=0o700)
    (other / "expires-at").write_text(PAST, encoding="ascii")
    _age(other)

    _run()

    assert other.exists()
    assert f"warning scratch_kept scratch/{name}" in _fsck().output


@owner_only
def test_a_walk_that_cannot_read_everything_gives_no_age(project: Path) -> None:
    _run("--sample", "2")
    [folder] = sorted((project / ".decoy" / "scratch").iterdir())
    (folder / "expires-at").unlink()
    hidden = folder / "sub"
    hidden.mkdir()
    _age(folder)
    hidden.chmod(0)

    result = _run()

    hidden.chmod(0o700)
    assert folder.exists() and list(folder.glob("*.csv"))
    assert "expiry cannot be read" in " ".join(result.output.split())


@owner_only
def test_a_scratch_root_that_cannot_be_listed_is_said_once(project: Path) -> None:
    _run("--sample", "2")
    scratch = project / ".decoy" / "scratch"
    scratch.chmod(0)

    result = _run()
    checked = _fsck()

    scratch.chmod(0o700)
    said = " ".join(result.output.split())
    assert said.count("scratch/ cannot be listed") == 1, result.output
    assert "warning scratch_kept scratch" in checked.output, checked.output


def test_a_folder_that_is_already_there_is_refused_and_left(project: Path) -> None:
    from decoy.cli.library import LibraryError

    library = _library(project)
    name = str(uuid.uuid4())
    with library.scratch("sample", name, ttl=timedelta(hours=1)) as first:
        first.write("rows.csv", b"a\n")

    with (
        pytest.raises(LibraryError),
        library.scratch("sample", name, ttl=timedelta(hours=1)),
    ):
        pass

    assert (first.path / "rows.csv").read_bytes() == b"a\n"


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


@pytest.mark.skipif(
    os.name != "posix" or os.geteuid() == 0, reason="file modes that stop a listing"
)
def test_fsck_reports_a_scope_it_cannot_list_and_goes_on(project: Path) -> None:
    _run()
    scope = project / ".decoy" / "library" / "refs" / "evidence" / "p"
    scope.mkdir(parents=True)
    scope.chmod(0)

    result = _fsck()

    scope.chmod(0o700)
    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "ref_unreadable" in result.output and "records checked" in result.output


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
