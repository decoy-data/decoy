"""C2b redesign: recovery acts only on files the journal proves, the evidence file is a batch
member, and one function removes the journal after every folder is synced.

Each case names its acceptance number (A1 to A11) from the redesign note. The faults are an
interrupt at a named point, a moved or copied folder, and a failed directory sync.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
from pathlib import Path
from unittest import mock

import pytest

from decoy import _atomic
from decoy._atomic import AtomicWriteError
from decoy._atomic_batch import StagedTarget, create_stage, folder_locks, publish_staged
from decoy.cli.io import _batch, _delivery
from decoy.cli.io._batch import JOURNAL_NAME, BatchStage, FolderJournal
from decoy.cli.run import _evidence
from tests.e2e.delivery_sink._support import project, run
from tests.e2e.delivery_sink.test_sink_batch_round2 import (
    _crash_at_commit,
    _interrupt_in_cleanup,
    _names,
    _new_evidence,
    _old,
)

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX directory locks and hard links")
INTERRUPT_EXIT = 130


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))


# --- A1 to A4: recovery changes a file only when the journal proves it -----------------------


@posix
def test_a1_a_moved_project_recovers_where_it_now_is(tmp_path: Path) -> None:
    out = tmp_path / "P" / "out"
    _old(out, ["b.csv"])
    _crash_at_commit(out, "a.csv", "b.csv")  # a.csv is new, b.csv replaced
    (tmp_path / "P").rename(tmp_path / "Q")
    (tmp_path / "P" / "out").mkdir(parents=True)
    (tmp_path / "P" / "out" / "a.csv").write_bytes(b"unrelated")

    stage = BatchStage(tmp_path / "Q" / "out")

    assert stage.recovery == "rolled_back"
    assert (tmp_path / "P" / "out" / "a.csv").read_bytes() == b"unrelated"
    assert not (tmp_path / "Q" / "out" / "a.csv").exists()
    assert (tmp_path / "Q" / "out" / "b.csv").read_bytes() == b"old-b.csv"
    assert _names(tmp_path / "Q" / "out") == ["b.csv"]  # no journal, no backup


@posix
def test_a2_a_copied_folder_is_refused_and_the_original_still_rolls_back(tmp_path: Path) -> None:
    out = tmp_path / "P" / "out"
    _old(out, ["b.csv"])
    _crash_at_commit(out, "a.csv", "b.csv")
    shutil.copytree(out, tmp_path / "R" / "out")

    stage = BatchStage(tmp_path / "R" / "out")

    assert stage.recovery == "refused"
    for folder in (out, tmp_path / "R" / "out"):
        assert (folder / "a.csv").read_bytes() == b"new-a.csv"
        assert (folder / "b.csv").read_bytes() == b"new-b.csv"
    assert (tmp_path / "R" / "out" / JOURNAL_NAME).exists()

    original = BatchStage(out)

    assert original.recovery == "rolled_back"
    assert not (out / "a.csv").exists()
    assert (out / "b.csv").read_bytes() == b"old-b.csv"


@posix
def test_a3_a_reused_name_is_refused_and_left_alone(tmp_path: Path) -> None:
    out = tmp_path / "o"
    _old(out, ["b.csv"])
    _crash_at_commit(out, "a.csv", "b.csv")
    (out / "a.csv").unlink()
    (out / "a.csv").write_bytes(b"someone else's file")

    stage = BatchStage(out)

    assert stage.recovery == "refused"
    assert (out / "a.csv").read_bytes() == b"someone else's file"
    assert (out / "b.csv").read_bytes() == b"new-b.csv"  # nothing was changed
    assert (out / JOURNAL_NAME).exists()


@posix
def test_a4_a_schema_2_journal_is_refused_and_changes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "o"
    _old(out, ["a.csv"])
    row = {
        "destination": str(out / "a.csv"),
        "stage": str(out / ".decoy-stage-111111111111.a.csv"),
        "backup": None,
        "mode": 0o644,
    }
    text = json.dumps({"schema": 2, "entries": [row]})
    (out / JOURNAL_NAME).write_text(text, encoding="utf-8")

    stage = BatchStage(out)

    assert stage.recovery == "refused"
    assert (out / "a.csv").read_bytes() == b"old-a.csv"
    assert (out / JOURNAL_NAME).read_text(encoding="utf-8") == text


@posix
def test_a_mismatched_journal_and_an_unreadable_one_have_their_own_refusal_text(
    tmp_path: Path,
) -> None:
    out = tmp_path / "o"
    _old(out, ["b.csv"])
    _crash_at_commit(out, "a.csv", "b.csv")
    (out / "a.csv").unlink()
    (out / "a.csv").write_bytes(b"someone else's file")
    assert BatchStage(out).journal_mismatch is True

    (out / JOURNAL_NAME).write_text("{", encoding="utf-8")
    unreadable = BatchStage(out)
    assert unreadable.recovery == "refused"
    assert unreadable.journal_mismatch is False


@posix
def test_guard_a_crash_with_an_evidence_member_restores_the_old_evidence(tmp_path: Path) -> None:
    out = tmp_path / "o"
    _old(out, ["a.csv"])
    _old(tmp_path, ["e.json"])
    _crash_at_commit(out, "a.csv", "../e.json")  # a member in another folder: a `..` path

    stage = BatchStage(out)

    assert stage.recovery == "rolled_back"
    assert (out / "a.csv").read_bytes() == b"old-a.csv"
    assert (tmp_path / "e.json").read_bytes() == b"old-e.json"


# --- A5 to A8: the evidence file goes live with the outputs, however the run is stopped ------


def _interrupt_in_evidence_write(evidence: Path):
    """Ctrl-C in the first `write_local_target` whose path is the live evidence file."""
    real = _evidence.write_local_target
    seen = {"hit": False}

    def write(path, data, mode):
        if Path(path) == evidence and not seen["hit"]:
            seen["hit"] = True
            raise KeyboardInterrupt
        return real(path, data, mode)

    return mock.patch.object(_evidence, "write_local_target", write)


def _litter(folder: Path) -> list[str]:
    return [
        p.name for p in folder.iterdir() if p.name.endswith(".attempt") or ".decoy-stage-" in p.name
    ]


@posix
@pytest.mark.parametrize("point", ["live_evidence_write", "batch_cleanup"])
def test_a5_an_interrupt_after_the_commit_leaves_new_evidence_in_a_fixed_folder(
    tmp_path: Path, point: str
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    patcher = (
        _interrupt_in_evidence_write(evidence)
        if point == "live_evidence_write"
        else _interrupt_in_cleanup()
    )
    with patcher:
        result = run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    # The evidence is a batch member now, so nothing writes the live file after the commit and
    # the first fault never fires: the run may finish. Either way both outputs and the evidence
    # are new.
    assert result.exit_code in (0, INTERRUPT_EXIT), (result.exit_code, result.output[-300:])
    assert (out / "t1.csv").read_bytes() != b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() != b"old-t2.csv"
    assert _new_evidence(evidence)
    assert _names(out) == ["t1.csv", "t2.csv"]
    assert _litter(tmp_path) == []


@posix
def test_a_fault_in_the_evidence_stage_write_delivers_nothing(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    real = _evidence.write_local_target

    def write(path, data, mode):
        if ".decoy-stage-" in Path(path).name:
            raise KeyboardInterrupt
        return real(path, data, mode)

    with mock.patch.object(_evidence, "write_local_target", write):
        result = run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert result.exit_code == INTERRUPT_EXIT, (result.exit_code, result.output[-300:])
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert json.loads(evidence.read_text(encoding="utf-8")) == {"old": True}
    assert _names(out) == ["t1.csv", "t2.csv"]
    assert _litter(tmp_path) == []


class _Killed(BaseException):
    """Stands for a process that dies the moment the batch commits."""


@posix
def test_a6_a_kill_right_after_the_commit_leaves_new_evidence(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    real = _batch.publish_staged

    def publish_then_die(*args, **kwargs):
        real(*args, **kwargs)
        raise _Killed

    with (
        mock.patch.object(_batch, "publish_staged", publish_then_die),
        mock.patch.object(_delivery.DeliverySink, "_reconcile", lambda *a, **k: None),
        pytest.raises(_Killed),
    ):
        run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert (out / "t1.csv").read_bytes() != b"old-t1.csv"
    assert _new_evidence(evidence)


@posix
def test_a7_an_uncertain_commit_leaves_outputs_and_evidence_both_new(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    real = _atomic.fsync_directory
    state = {"fired": False}

    def flaky(directory):
        replaced = (out / "t1.csv").read_bytes() != b"old-t1.csv"
        if not state["fired"] and replaced and not (out / JOURNAL_NAME).exists():
            state["fired"] = True  # the sync after the journal's unlink
            raise OSError(errno.EIO, "sync refused")
        return real(directory)

    with mock.patch.object(_atomic, "fsync_directory", flaky):
        run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert state["fired"]
    assert (out / "t1.csv").read_bytes() != b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() != b"old-t2.csv"
    assert _new_evidence(evidence)


@posix
def test_a8_an_interrupt_in_the_evidence_publish_of_a_run_folder_still_publishes_it(
    tmp_path: Path,
) -> None:
    _root, yml = project(tmp_path)
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    with _interrupt_in_evidence_write(evidence):
        result = run(yml, "--evidence-out", str(evidence))
    assert result.exit_code == INTERRUPT_EXIT, (result.exit_code, result.output[-300:])
    assert _new_evidence(evidence)
    assert not list(tmp_path.rglob("*.attempt"))


# --- A9 to A11: every touched folder is synced before the first replace and before the unlink -


def _two_folder_batch(tmp_path: Path) -> tuple[Path, Path, list[StagedTarget]]:
    out = tmp_path / "out"
    sub = out / "sub"
    sub.mkdir(parents=True)
    targets = []
    for folder, name in ((out, "a.csv"), (sub, "b.csv")):
        (folder / name).write_bytes(b"old-" + name.encode())
        staged, created = create_stage(folder / name)
        staged.write_bytes(b"new-" + name.encode())
        targets.append(StagedTarget(folder / name, staged, created))
    return out, sub, targets


def _is_journal(path: object) -> bool:
    return Path(str(path)).name == JOURNAL_NAME


@posix
def test_a9_every_folder_is_synced_after_its_last_backup_and_before_the_first_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, sub, targets = _two_folder_batch(tmp_path)
    events: list[tuple[str, Path]] = []
    real_backup, real_sync, real_publish = (
        _atomic._backup,
        _atomic.fsync_directory,
        _atomic._publish,
    )

    def backup(real: Path, name: str) -> None:
        real_backup(real, name)
        events.append(("backup", Path(name).parent))

    def sync(directory: Path) -> None:
        events.append(("sync", Path(directory)))
        real_sync(directory)

    def publish(tmp: str, real: Path, bits: int, mode):
        if not _is_journal(real):
            events.append(("publish", Path(real).parent))
        return real_publish(tmp, real, bits, mode)

    monkeypatch.setattr(_atomic, "_backup", backup)
    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    monkeypatch.setattr(_atomic, "_publish", publish)

    publish_staged(targets, placing=lambda: None, journal=FolderJournal(out))

    first = next(i for i, e in enumerate(events) if e[0] == "publish")
    for folder in (out.resolve(), sub.resolve()):
        last_backup = max(i for i, e in enumerate(events) if e == ("backup", folder))
        synced = [i for i, e in enumerate(events) if e == ("sync", folder)]
        assert any(last_backup < i < first for i in synced), folder


def _fail_second_replace(monkeypatch: pytest.MonkeyPatch, state: dict) -> None:
    real = _atomic._publish
    seen = {"n": 0}

    def publish(tmp: str, target: Path, bits: int, mode):
        if not _is_journal(target):
            seen["n"] += 1
            if seen["n"] == 2:
                state["rolling"] = True
                raise OSError(errno.EIO, "disk fault")
        return real(tmp, target, bits, mode)

    monkeypatch.setattr(_atomic, "_publish", publish)


@posix
def test_a10_every_folder_is_synced_after_the_last_restore_and_before_the_journal_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, sub, targets = _two_folder_batch(tmp_path)
    _fail_second_replace(monkeypatch, {"rolling": False})
    events: list[tuple[str, Path | None]] = []
    real_replace, real_sync, real_unlink = os.replace, _atomic.fsync_directory, Path.unlink

    def replace(src, dst, *args, **kwargs):
        if str(src).endswith(".bak"):
            events.append(("restore", Path(dst).parent))
        return real_replace(src, dst, *args, **kwargs)

    def sync(directory: Path) -> None:
        events.append(("sync", Path(directory)))
        real_sync(directory)

    def unlink(path: Path, *args, **kwargs):
        if _is_journal(path):
            events.append(("unlink", None))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    monkeypatch.setattr(Path, "unlink", unlink)

    with pytest.raises(AtomicWriteError):
        publish_staged(targets, placing=lambda: None, journal=FolderJournal(out))

    last_restore = max(i for i, e in enumerate(events) if e[0] == "restore")
    gone = next(i for i, e in enumerate(events) if e[0] == "unlink")
    for folder in (out.resolve(), sub.resolve()):
        synced = [i for i, e in enumerate(events) if e == ("sync", folder)]
        assert any(last_restore < i < gone for i in synced), folder


@posix
def test_a11_a_failed_sync_during_rollback_keeps_the_journal_and_the_next_open_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, sub, targets = _two_folder_batch(tmp_path)
    state: dict = {"rolling": False}
    _fail_second_replace(monkeypatch, state)
    real_sync = _atomic.fsync_directory

    def sync(directory: Path) -> None:
        if state["rolling"] and Path(directory) == sub:
            raise OSError(errno.EIO, "power fault")
        real_sync(directory)

    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    with pytest.raises(AtomicWriteError):
        publish_staged(targets, placing=lambda: None, journal=FolderJournal(out))
    assert (out / JOURNAL_NAME).exists()

    monkeypatch.undo()
    journal = FolderJournal(out)
    with folder_locks() as hold:
        journal.recover(hold)

    assert journal.rolled_back is True
    assert (out / "a.csv").read_bytes() == b"old-a.csv"
    assert (sub / "b.csv").read_bytes() == b"old-b.csv"
    assert not (out / JOURNAL_NAME).exists()


@posix
def test_guard_a_second_undo_after_an_interrupt_between_two_restores_finishes_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy import _atomic_batch

    out = tmp_path / "o"
    _old(out, ["a.csv", "b.csv"])
    _crash_at_commit(out, "a.csv", "b.csv")
    entries = _batch.decode((out / JOURNAL_NAME).read_bytes(), out)
    real, calls = os.replace, {"n": 0}

    def replace(src, dst, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        _atomic_batch.undo(entries)
    monkeypatch.undo()

    assert _atomic_batch.undo(entries) is True
    assert (out / "a.csv").read_bytes() == b"old-a.csv"
    assert (out / "b.csv").read_bytes() == b"old-b.csv"


# --- edges the redesign still had ------------------------------------------------------------


@posix
def test_b1_an_interrupt_after_the_journal_is_gone_keeps_the_committed_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, sub, targets = _two_folder_batch(tmp_path)
    gone = {"journal": False}
    real_unlink, real_sync = Path.unlink, _atomic.fsync_directory

    def unlink(path: Path, *args, **kwargs):
        real_unlink(path, *args, **kwargs)
        if _is_journal(path):
            gone["journal"] = True

    def sync(directory: Path) -> None:
        if gone["journal"]:
            raise KeyboardInterrupt  # Ctrl-C in the sync that follows the unlink
        real_sync(directory)

    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(_atomic, "fsync_directory", sync)

    with pytest.raises(KeyboardInterrupt):
        publish_staged(targets, placing=lambda: None, journal=FolderJournal(out))

    # The unlink is the commit point: a journal that is gone cannot be rolled back from.
    assert (out / "a.csv").read_bytes() == b"new-a.csv"
    assert (sub / "b.csv").read_bytes() == b"new-b.csv"
    assert not (out / JOURNAL_NAME).exists()


@posix
def test_b2_a_vanished_destination_folder_is_a_mismatch_not_a_silent_open(tmp_path: Path) -> None:
    out = tmp_path / "o"
    _old(out, ["a.csv"])
    _crash_at_commit(out, "a.csv", "sub/b.csv")
    shutil.rmtree(out / "sub")

    stage = BatchStage(out)

    assert stage.recovery == "refused"
    assert stage.journal_mismatch is True
    assert (out / "a.csv").read_bytes() == b"new-a.csv"  # nothing was changed
    assert (out / JOURNAL_NAME).exists()


@posix
def test_b3_an_evidence_path_in_a_new_folder_still_delivers(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    evidence = tmp_path / "absent" / "deeper" / "e.json"

    result = run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))

    assert result.exit_code == 0, result.output[-400:]
    assert _new_evidence(evidence)
    assert _names(out) == ["t1.csv", "t2.csv"]


@posix
def test_b4_folders_made_for_a_target_are_synced_with_their_parents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.publication import StageDecision

    out = tmp_path / "o"
    out.mkdir()
    synced: list[Path] = []
    real_sync = _atomic.fsync_directory
    monkeypatch.setattr(
        _atomic, "fsync_directory", lambda d: (synced.append(Path(d)), real_sync(d))[1]
    )

    stage = BatchStage(out)
    stage.reserve(out / "a" / "b" / "t.csv").write_bytes(b"x")
    stage.deliver(StageDecision(True, frozenset()), lambda: None)

    assert (out / "a" / "b" / "t.csv").read_bytes() == b"x"
    assert {out.resolve(), (out / "a").resolve(), (out / "a" / "b").resolve()} <= {
        p.resolve() for p in synced
    }


@posix
def test_b5_names_with_a_backslash_or_a_newline_round_trip_through_the_journal(
    tmp_path: Path,
) -> None:
    out = tmp_path / "o"
    out.mkdir()
    names = ["back\\slash.csv", "new\nline.csv"]
    targets = []
    for name in names:
        (out / name).write_bytes(b"old")
        staged, created = create_stage(out / name)
        staged.write_bytes(b"new")
        targets.append(StagedTarget(out / name, staged, created))

    publish_staged(targets, placing=lambda: None, journal=FolderJournal(out))

    assert [(out / n).read_bytes() for n in names] == [b"new", b"new"]
    assert not (out / JOURNAL_NAME).exists()


@posix
def test_b6_a_chunked_run_recovers_a_crashed_batch_before_it_writes(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")  # the crashed batch left new files and a journal

    result = run(yml, "--out-dir", str(out), "--chunked")

    assert result.exit_code == 0, result.output[-400:]
    assert "delivery_rolled_back" in result.output
    assert not (out / JOURNAL_NAME).exists()


@posix
def test_b6_a_chunked_run_refuses_a_journal_for_files_that_are_not_the_batchs(
    tmp_path: Path,
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv")
    (out / "t1.csv").write_bytes(b"someone else's file")

    result = run(yml, "--out-dir", str(out), "--chunked")

    assert result.exit_code == 3, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == b"someone else's file"
    assert (out / JOURNAL_NAME).exists()


@posix
def test_b7_a_chunked_run_stops_when_the_journal_cannot_be_applied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")
    new_t1 = (out / "t1.csv").read_bytes()

    def stuck(self: FolderJournal, hold: object) -> None:
        raise AtomicWriteError(_atomic.ATOMIC_ROLLBACK_INCOMPLETE)

    monkeypatch.setattr(FolderJournal, "recover", stuck)

    result = run(yml, "--out-dir", str(out), "--chunked")

    assert result.exit_code == 3, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == new_t1  # no target was replaced
    assert (out / JOURNAL_NAME).exists()
