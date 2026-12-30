"""C2b: a fixed folder delivers through the journalled batch.

AT-20 (`--out-dir` and an absolute-target project run), AT-21 (recovery at open), AT-35
(quarantine), AT-49 and AT-82 in their strict form, AT-88 (a host with no folder lock).
"""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from unittest import mock

import pytest

from decoy import _atomic, _private_file
from tests.e2e.delivery_sink._support import document, latest, project, run
from tests.e2e.delivery_sink.test_sink_receipts import _quarantine, _quarantined

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX directory locks and hard links")
JOURNAL = ".decoy-batch.journal"
STAGE = ".decoy-stage-"


def _fail_batch_replace(n: int):
    """Fail the n-th replace of the batch itself (the writers' own replaces are untouched)."""
    real = _atomic._publish
    calls = {"n": 0}

    def flaky(tmp, real_path, bits, mode):
        if Path(real_path).name.startswith(STAGE):
            return real(tmp, real_path, bits, mode)
        calls["n"] += 1
        if calls["n"] == n:
            raise OSError(errno.EIO, "disk fault")
        return real(tmp, real_path, bits, mode)

    return mock.patch.object(_atomic, "_publish", flaky)


def _old_files(folder: Path, names: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"old-" + name.encode())


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


@posix
def test_at49_at82_an_out_dir_run_is_strict(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    out = tmp_path / "out_here"
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output
    assert _names(out) == ["t1.csv", "t2.csv"]
    doc = document(result)
    assert doc["delivery"]["mode"] == "strict"
    assert doc["delivery"]["outcome"] == "delivered"
    assert latest(root) is None


@posix
def test_at82_an_absolute_only_project_run_is_strict_with_no_run_folder(tmp_path: Path) -> None:
    root, yml = project(tmp_path, targets="absolute")
    result = run(yml)
    assert result.exit_code == 0, result.output
    assert _names(tmp_path / "abs") == ["t1.csv", "t2.csv"]
    assert not (root / "out").exists()
    assert document(result)["delivery"]["mode"] == "strict"


@posix
def test_at20_out_dir_a_failed_second_replace_keeps_the_old_bytes_of_all_three(
    tmp_path: Path,
) -> None:
    _root, yml = project(tmp_path, tables=3)
    out = tmp_path / "o"
    _old_files(out, ["t1.csv", "t2.csv", "t3.csv"])
    with _fail_batch_replace(2):
        result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    for name in ("t1.csv", "t2.csv", "t3.csv"):
        assert (out / name).read_bytes() == b"old-" + name.encode()
    assert _names(out) == ["t1.csv", "t2.csv", "t3.csv"]  # no backup, temp or journal
    assert document(result)["delivery"]["mode"] == "strict"


@posix
def test_at20_project_run_a_failed_second_replace_keeps_old_bytes_and_latest(
    tmp_path: Path,
) -> None:
    root, yml = project(tmp_path, tables=3, targets="absolute")
    _old_files(tmp_path / "abs", ["t1.csv", "t2.csv", "t3.csv"])
    with _fail_batch_replace(2):
        result = run(yml)
    assert result.exit_code == 3, result.output[-400:]
    for name in ("t1.csv", "t2.csv", "t3.csv"):
        assert (tmp_path / "abs" / name).read_bytes() == b"old-" + name.encode()
    assert _names(tmp_path / "abs") == ["t1.csv", "t2.csv", "t3.csv"]
    assert latest(root) is None


@posix
def test_at21_the_next_open_restores_a_crashed_batch_and_says_so(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    out.mkdir()
    (out / "t1.csv").write_bytes(b"half-new")  # replaced, then the process died
    (out / ".t1.csv.decoy-aaaaaaaaaaaa.bak").write_bytes(b"old-t1")
    (out / "stray.csv").write_bytes(b"new-file")  # created by the dead batch
    backup = os.lstat(out / ".t1.csv.decoy-aaaaaaaaaaaa.bak")
    new_t1, new_stray = os.lstat(out / "t1.csv"), os.lstat(out / "stray.csv")

    def made(info: os.stat_result) -> list[int]:
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]

    entries = [
        {
            "destination": "t1.csv",
            "stage": ".decoy-stage-111111111111.t1.csv",
            "backup": ".t1.csv.decoy-aaaaaaaaaaaa.bak",
            "mode": 0o644,
            "new": made(new_t1),
            "old": [backup.st_dev, backup.st_ino],
        },
        {
            "destination": "stray.csv",
            "stage": ".decoy-stage-222222222222.stray.csv",
            "backup": None,
            "mode": 0o644,
            "new": made(new_stray),
            "old": None,
        },
    ]
    (out / JOURNAL).write_text(json.dumps({"schema": 3, "entries": entries}), encoding="utf-8")

    result = run(yml, "--out-dir", str(out))

    assert result.exit_code == 0, result.output[-400:]
    assert [
        w["code"] for w in json.loads(result.output[result.output.index("{") :])["warnings"]
    ] == ["delivery_rolled_back"]
    assert not (out / "stray.csv").exists()
    assert not (out / JOURNAL).exists()
    assert (out / "t1.csv").read_bytes() != b"half-new"  # this run delivered its own table


@posix
def test_at32_a_journal_the_reader_refuses_stops_the_run_and_changes_nothing(
    tmp_path: Path,
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old_files(out, ["t1.csv"])
    (out / JOURNAL).write_text('{"schema": 2, "entries": []}', encoding="utf-8")
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert "publication_failed" in result.output
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert _names(out) == [JOURNAL, "t1.csv"]


@posix
def test_at35_a_failed_batch_leaves_no_new_quarantine_file(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    _quarantine(yml)
    out = tmp_path / "o"
    _old_files(out, ["t1.csv", "t2.csv"])
    with mock.patch("decoy_engine.run_pipeline", _quarantined(3)), _fail_batch_replace(2):
        result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert _names(out) == ["t1.csv", "t2.csv"]  # no q.jsonl and no staged copy


@posix
def test_at35_a_delivered_batch_publishes_the_quarantine_only_with_rows(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    _quarantine(yml)
    out = tmp_path / "o"
    with mock.patch("decoy_engine.run_pipeline", _quarantined(3)):
        result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert _names(out) == ["q.jsonl", "t1.csv", "t2.csv"]
    out2 = tmp_path / "o2"
    with mock.patch("decoy_engine.run_pipeline", _quarantined(0)):
        assert run(yml, "--out-dir", str(out2)).exit_code == 0
    assert _names(out2) == ["t1.csv", "t2.csv"]


# --- AT-88: no folder lock -----------------------------------------------------------------


@pytest.fixture
def no_flock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "decoy-home"
    monkeypatch.setenv("DECOY_HOME", str(home))
    monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    return home


def test_at88a_without_a_folder_lock_the_run_says_in_place_and_writes_no_journal(
    tmp_path: Path, no_flock: Path
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old_files(out, ["t1.csv", "t2.csv"])
    with _fail_batch_replace(2):
        result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() == b"old-t2.csv"
    assert _names(out) == ["t1.csv", "t2.csv"]
    assert document(result)["delivery"]["mode"] == "in_place"


def test_at88_without_a_folder_lock_a_good_run_delivers_in_place(
    tmp_path: Path, no_flock: Path
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert _names(out) == ["t1.csv", "t2.csv"]
    assert document(result)["delivery"]["mode"] == "in_place"


def test_at88f_init_beside_a_file_named_like_the_old_lock_claim(
    tmp_path: Path, no_flock: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from decoy.__main__ import app

    folder = tmp_path / "fresh"
    folder.mkdir()
    monkeypatch.chdir(folder)
    (folder / "input.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
    result = CliRunner().invoke(
        app,
        [
            "init",
            "input.csv",
            "--preset",
            "generate",
            "--has-header",
            "-o",
            ".decoy-batch.lock.yaml",
            "--quiet",
        ],
    )
    assert result.exit_code == 0, result.output
    assert (folder / ".decoy-batch.lock.yaml").is_file()
    assert len(list(folder.iterdir())) >= 3  # input, the named config and its snapshot
