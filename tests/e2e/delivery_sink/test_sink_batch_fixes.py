"""C2b fix round 1: archive member names, the no-lock result, sync faults, AT-30 (A)."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import tarfile
import zipfile
from pathlib import Path
from unittest import mock

import pytest
import yaml

from decoy import _atomic, _private_file
from decoy.cli.run import _evidence
from decoy.cli.run._context import EvidenceWriteRefusal
from tests.e2e.delivery_sink._support import document, project, run

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX directory locks and hard links")
JOURNAL = ".decoy-batch.journal"


@pytest.fixture
def no_flock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "decoy-home"
    monkeypatch.setenv("DECOY_HOME", str(home))
    monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    return home


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))


def _old(folder: Path, names: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"old-" + name.encode())


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _rename_targets(yml: Path, names: dict[str, str]) -> None:
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    for table, name in names.items():
        cfg["targets"][table]["path"] = name
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


@pytest.mark.parametrize("lock", [True, False], ids=["locked", "no_lock"])
def test_b1_archive_members_are_named_after_the_final_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lock: bool
) -> None:
    if not lock:
        monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    elif os.name == "nt":
        pytest.skip("no folder lock on this host")
    _root, yml = project(tmp_path)
    _rename_targets(yml, {"t1": "t1.csv.zip", "t2": "t2.csv.tar.gz"})
    digests = []
    for n in (1, 2):
        out = tmp_path / f"o{n}"
        result = run(yml, "--out-dir", str(out))
        assert result.exit_code == 0, result.output[-400:]
        assert _names(out) == ["t1.csv.zip", "t2.csv.tar.gz"]
        with zipfile.ZipFile(out / "t1.csv.zip") as z:
            assert z.namelist() == ["t1.csv"]
        with tarfile.open(out / "t2.csv.tar.gz") as t:
            assert t.getnames() == ["t2.csv"]
        digests.append([hashlib.sha256((out / p).read_bytes()).hexdigest() for p in _names(out)])
    assert digests[0] == digests[1]  # no random staged name reaches the bytes


def test_b2_without_a_folder_lock_every_table_reports_delivered(
    tmp_path: Path, no_flock: Path
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    doc = document(result)
    assert doc["delivery"]["mode"] == "in_place"
    assert doc["delivery"]["outcome"] == "delivered"
    assert [t["delivery"]["state"] for t in doc["tables"]] == ["delivered", "delivered"]
    assert all(t["delivery"]["output"] is not None for t in doc["tables"])


def test_b2_without_a_folder_lock_a_failed_batch_reports_nothing(
    tmp_path: Path, no_flock: Path
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    real = _atomic._publish
    calls = {"n": 0}

    def flaky(tmp, real_path, bits, mode):
        if Path(real_path).name.startswith(".decoy-stage-"):
            return real(tmp, real_path, bits, mode)
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(errno.EIO, "disk fault")
        return real(tmp, real_path, bits, mode)

    with mock.patch.object(_atomic, "_publish", flaky):
        result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    doc = document(result)
    assert doc["delivery"]["outcome"] == "nothing"
    assert [t["delivery"]["state"] for t in doc["tables"]] == ["none", "none"]


def _fail_sync_once(out: Path, when_new: bool):
    """Fail the first folder sync that happens while the journal exists, before the commit.

    `when_new` False hits the sync of the journal write (the old files are still in place);
    True hits the pre-commit sync (the new files are already replaced).
    """
    real = _atomic.fsync_directory
    state = {"fired": False}

    def flaky(directory):
        if not state["fired"] and (out / JOURNAL).exists():
            replaced = (out / "t1.csv").read_bytes() != b"old-t1.csv"
            if replaced == when_new:
                state["fired"] = True
                raise OSError(errno.EIO, "sync refused")
        return real(directory)

    return mock.patch.object(_atomic, "fsync_directory", flaky), state


@posix
@pytest.mark.parametrize("when_new", [False, True], ids=["journal_write_sync", "pre_commit_sync"])
def test_h1_a_sync_failure_before_the_commit_is_a_write_failure(
    tmp_path: Path, when_new: bool
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    patcher, state = _fail_sync_once(out, when_new)
    with patcher:
        result = run(yml, "--out-dir", str(out))
    assert state["fired"]
    assert result.exit_code == 3, result.output[-400:]
    assert "publication_failed" in result.output
    doc = document(result)
    assert doc["delivery"]["outcome"] == "nothing"
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() == b"old-t2.csv"
    assert _names(out) == ["t1.csv", "t2.csv"]  # no journal, backup or staged file
    assert "folder_commit_uncertain" not in result.output


@posix
def test_at30_a_failed_attempt_evidence_delivers_nothing_and_keeps_the_old_evidence(
    tmp_path: Path,
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    live = tmp_path / "e.json"
    live.write_text(json.dumps({"old": True}), encoding="utf-8")
    with mock.patch.object(_evidence, "write_attempts", side_effect=EvidenceWriteRefusal("x")):
        result = run(yml, "--out-dir", str(out), "--evidence-out", str(live))
    assert result.exit_code == 3, result.output[-500:]
    assert json.loads(live.read_text(encoding="utf-8")) == {"old": True}
    assert not out.exists() or _names(out) == []
    assert not list(tmp_path.glob(".*.attempt"))
