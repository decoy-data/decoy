"""C2b fix round 2: one resolved record per batch entry, owner-only stages, the commit order,
interrupts after the commit, the writers' destination rules and a withheld `--integrity-out`.

Each case names the Codex round-1 finding it pins (F1 to F7). They use only the stage's own
surface (`BatchStage`) or a CLI run, so they read the same on any head.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock

import pytest
import yaml

from decoy import _atomic
from decoy.cli.io import _delivery
from decoy.cli.io._batch import JOURNAL_NAME, BatchStage
from decoy.cli.run import _deliver, _evidence
from tests.e2e.delivery_sink._support import document, post_scan, project, run

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX directory locks and hard links")
INTERRUPT_EXIT = 130


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _old(folder: Path, names: list[str], mode: int | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"old-" + name.encode())
        if mode is not None:
            (folder / name).chmod(mode)


def _rename_targets(yml: Path, names: dict[str, str]) -> None:
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    for table, name in names.items():
        cfg["targets"][table]["path"] = name
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def _decision(deliver: bool = True):
    from decoy_engine.publication import StageDecision

    return StageDecision(deliver, frozenset())


def _new_evidence(path: Path) -> bool:
    live = json.loads(path.read_text(encoding="utf-8"))
    return "old" not in live and bool(live.get("run_id"))


# A batch that dies at its commit point: every target replaced, the journal still on disk.
_CRASH_AT_COMMIT = """
import os, sys
from pathlib import Path
from decoy.cli.io._batch import BatchStage, FolderJournal
from decoy_engine.publication import StageDecision
folder = Path(sys.argv[1])
stage = BatchStage(folder)
for rel in sys.argv[2:]:
    stage.reserve(folder / rel).write_bytes(b"new-" + rel.encode())
FolderJournal.retire = lambda self: os._exit(9)
stage.deliver(StageDecision(True, frozenset()), lambda: None)
"""


def _crash_at_commit(folder: Path, *targets: str) -> None:
    died = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(_CRASH_AT_COMMIT), str(folder), *targets],
        check=False,
    )
    assert died.returncode == 9
    assert (folder / JOURNAL_NAME).exists()


# --- F1: the journal, the locks and the publish agree on every destination ------------------


@posix
def test_f1_recovery_of_a_subfolder_target_restores_only_that_target(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _old(out, ["a.csv"])  # an unrelated file with the same name as the subfolder target
    _crash_at_commit(out, "sub/a.csv")
    assert (out / "sub" / "a.csv").read_bytes() == b"new-sub/a.csv"

    stage = BatchStage(out)

    assert stage.recovery == "rolled_back"
    assert (out / "a.csv").read_bytes() == b"old-a.csv"
    assert not (out / "sub" / "a.csv").exists()
    assert _names(out) == ["a.csv", "sub"]
    assert _names(out / "sub") == []


@posix
def test_f1_targets_in_two_subfolders_deliver_together(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    _rename_targets(yml, {"t1": "s1/t1.csv", "t2": "s2/t2.csv"})
    out = tmp_path / "o"
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert _names(out) == ["s1", "s2"]
    assert _names(out / "s1") == ["t1.csv"]
    assert _names(out / "s2") == ["t2.csv"]
    assert document(result)["delivery"]["outcome"] == "delivered"


# --- F2: an interrupt after the commit still publishes the run's evidence ------------------


def _interrupt_in_cleanup():
    """Ctrl-C while the committed batch drops its backups."""
    from decoy import _atomic_batch

    real = _atomic_batch._settle

    def settle(*args, **kwargs):
        real(*args, **kwargs)
        raise KeyboardInterrupt

    return mock.patch.object(_atomic_batch, "_settle", settle)


@posix
@pytest.mark.parametrize("point", ["link_current", "batch_cleanup"])
def test_f2_an_interrupt_after_the_commit_leaves_the_new_evidence_live(
    tmp_path: Path, point: str
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    evidence = tmp_path / "e.json"
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    patcher = (
        mock.patch.object(_delivery.DeliverySink, "_link_current", side_effect=KeyboardInterrupt)
        if point == "link_current"
        else _interrupt_in_cleanup()
    )
    with patcher:
        result = run(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert result.exit_code == INTERRUPT_EXIT, (result.exit_code, result.output[-300:])
    assert (out / "t1.csv").read_bytes() != b"old-t1.csv"
    assert _new_evidence(evidence)
    assert _names(out) == ["t1.csv", "t2.csv"]  # no journal, backup or stage left
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".attempt")]


# --- F3: stages are owner-only; the final mode is applied at publish -----------------------


@posix
def test_f3_stages_stay_owner_only_under_a_wide_umask(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"], mode=0o600)
    seen: list[int] = []
    real = _evidence.write_attempts

    def spy(ctx, staged):
        seen.extend(
            stat.S_IMODE(p.stat().st_mode) for p in out.iterdir() if p.name.startswith(".decoy-")
        )
        return real(ctx, staged)

    old = os.umask(0o022)
    try:
        with mock.patch.object(_evidence, "write_attempts", spy):
            result = run(yml, "--out-dir", str(out))
    finally:
        os.umask(old)
    assert result.exit_code == 0, result.output[-400:]
    assert len(seen) == 2 and set(seen) == {0o600}
    for name in ("t1.csv", "t2.csv"):
        assert stat.S_IMODE((out / name).stat().st_mode) == 0o600


@posix
def test_f3_a_umask_without_owner_read_still_delivers_with_the_umask_mode(tmp_path: Path) -> None:
    out = tmp_path / "o"
    out.mkdir()
    old = os.umask(0o477)
    try:
        stage = BatchStage(out)
        with stage.reserve(out / "a.csv").open("wb") as handle:  # how a writer fills it
            handle.write(b"new")
        receipt = stage.deliver(_decision(), lambda: None)
    finally:
        os.umask(old)
    assert receipt.state == "delivered"
    assert stat.S_IMODE((out / "a.csv").stat().st_mode) == 0o200  # what a new file gets
    (out / "a.csv").chmod(0o600)
    assert (out / "a.csv").read_bytes() == b"new"
    assert _names(out) == ["a.csv"]


# --- F4: the commit is durable before the backups go; a cleanup fault keeps the commit -----


@posix
def test_f4_the_journal_removal_is_synced_before_any_backup_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "o"
    _old(out, ["a.csv", "b.csv"])
    events: list[str] = []
    real_unlink, real_sync, real_path_unlink = os.unlink, _atomic.fsync_directory, Path.unlink

    def unlink(path, *args, **kwargs):
        if str(path).endswith(".bak"):
            events.append("backup")
        return real_unlink(path, *args, **kwargs)

    def path_unlink(self: Path, *args, **kwargs):
        result = real_path_unlink(self, *args, **kwargs)
        if self.name == JOURNAL_NAME:
            events.append("journal")
        return result

    def sync(directory):
        events.append("sync")
        return real_sync(directory)

    stage = BatchStage(out)
    for name in ("a.csv", "b.csv"):
        stage.reserve(out / name).write_bytes(b"new")
    monkeypatch.setattr(os, "unlink", unlink)
    monkeypatch.setattr(Path, "unlink", path_unlink)
    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    receipt = stage.deliver(_decision(), lambda: None)
    monkeypatch.undo()

    assert receipt.state == "delivered"
    after = events[events.index("journal") + 1 :]
    assert "backup" in after
    assert "sync" in after[: after.index("backup")]
    assert _names(out) == ["a.csv", "b.csv"]


@posix
def test_f4_a_backup_that_cannot_be_removed_after_the_commit_still_reports_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    real_unlink = os.unlink

    def unlink(path, *args, **kwargs):
        if str(path).endswith(".bak"):
            raise OSError(errno.EIO, "cannot remove")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    result = run(yml, "--out-dir", str(out))
    monkeypatch.undo()
    assert result.exit_code == 0, result.output[-400:]
    assert document(result)["delivery"]["outcome"] == "delivered"
    body = json.loads(result.output[result.output.index("{") :])
    assert [w["code"] for w in body["warnings"]] == ["delivery_cleanup_incomplete"]
    assert (out / "t1.csv").read_bytes() != b"old-t1.csv"


# --- F5: every journal the writer makes, the reader takes back -----------------------------


@posix
def test_f5_a_crashed_batch_of_65_targets_is_rolled_back(tmp_path: Path) -> None:
    out = tmp_path / "o"
    names = [f"t{i:02d}.csv" for i in range(65)]
    _old(out, names)
    _crash_at_commit(out, *names)

    stage = BatchStage(out)

    assert stage.recovery == "rolled_back"
    assert all((out / n).read_bytes() == b"old-" + n.encode() for n in names)
    assert _names(out) == names


@posix
def test_f5_a_crashed_batch_through_an_absolute_link_restores_the_linked_file(
    tmp_path: Path,
) -> None:
    out = tmp_path / "o"
    _old(out, ["actual.csv"])
    (out / "alias.csv").symlink_to(out / "actual.csv")
    _crash_at_commit(out, "alias.csv")
    assert (out / "actual.csv").read_bytes() == b"new-alias.csv"

    stage = BatchStage(out)

    assert stage.recovery == "rolled_back"
    assert (out / "actual.csv").read_bytes() == b"old-actual.csv"
    assert (out / "alias.csv").is_symlink()
    assert _names(out) == ["actual.csv", "alias.csv"]


# --- F6: the batch keeps the writers' destination rules ------------------------------------


@posix
def test_f6_a_fifo_target_is_refused_and_left_a_fifo(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    out = tmp_path / "o"
    out.mkdir()
    os.mkfifo(out / "t1.csv")
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert stat.S_ISFIFO(os.lstat(out / "t1.csv").st_mode)
    assert _names(out) == ["t1.csv"]


@posix
def test_f6_a_final_link_another_user_owns_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "o"
    _old(out, ["actual.csv"])
    (out / "alias.csv").symlink_to(out / "actual.csv")
    stage = BatchStage(out)
    me = os.geteuid()
    monkeypatch.setattr(os, "geteuid", lambda: me + 1)  # the link now belongs to someone else
    with pytest.raises(_atomic.AtomicWriteError) as caught:
        stage.reserve(out / "alias.csv")
    monkeypatch.undo()
    assert caught.value.errno == errno.EPERM
    assert (out / "actual.csv").read_bytes() == b"old-actual.csv"
    assert _names(out) == ["actual.csv", "alias.csv"]


@posix
def test_f6_a_long_legal_name_is_staged_backed_up_and_delivered(tmp_path: Path) -> None:
    _root, yml = project(tmp_path, tables=1)
    long = "t" * 236 + ".csv"  # 240 bytes: legal, but too long for a fixed stage prefix
    _rename_targets(yml, {"t1": long})
    out = tmp_path / "o"
    _old(out, [long])
    result = run(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert (out / long).read_bytes() != b"old-" + long.encode()
    assert _names(out) == [long]


# --- F7: a withheld run replaces an explicit `--integrity-out` with its own verdict ---------


@posix
def test_f7_a_withheld_fixed_folder_run_writes_its_own_integrity_report(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    post_scan(yml)
    out = tmp_path / "o"
    explicit = tmp_path / "report.json"
    explicit.write_text("an earlier verdict\n", encoding="utf-8")
    with mock.patch.object(_deliver, "_gate_withholds", lambda *_a, **_k: True):
        result = run(yml, "--out-dir", str(out), "--integrity-out", str(explicit))
    assert result.exit_code == 4, result.output[-600:]
    assert json.loads(explicit.read_text(encoding="utf-8"))
    assert not out.exists() or _names(out) == []
