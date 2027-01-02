"""`publish_staged` and the batch journal of a fixed folder (DELIV C2b).

AT-20 (unit form), AT-21, AT-28, AT-32, AT-34 and AT-88 (the no-`fcntl` branch).
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from decoy import _atomic, _atomic_batch, _private_file
from decoy._atomic import AtomicWriteError
from decoy._atomic_batch import (
    FileId,
    LocalTarget,
    StagedTarget,
    create_stage,
    file_id,
    folder_locks,
    publish_local_targets,
    publish_staged,
)
from decoy.cli.io._batch import JOURNAL_NAME, FolderJournal, claim_dir, receipt_for

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX directory locks and hard links")


def _stage(folder: Path, name: str, data: bytes) -> StagedTarget:
    staged, created = create_stage(folder / name)
    staged.write_bytes(data)
    return StagedTarget(folder / name, staged, created)


def _recover(journal: FolderJournal) -> None:
    with folder_locks() as hold:
        journal.recover(hold)


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _fail_on_call(monkeypatch: pytest.MonkeyPatch, n: int) -> None:
    real = _atomic._publish
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> bool:
        calls["n"] += 1
        if calls["n"] == n:
            raise OSError(errno.EIO, "disk fault")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", flaky)


def _journal_text(entries: list[dict], **extra: object) -> str:
    return json.dumps({"schema": 3, "entries": entries, **extra})


def _entry(
    folder: Path, name: str, backup: str | None, mode: int = 0o644, *, made: bool = True
) -> dict:
    """A journal row as the writer records it: the destination relative to the journal's folder,
    bare stage and backup names, and the identity of the file the batch made (`made`; else a
    file that was never published) and of the one it replaced."""
    token = secrets.token_hex(6)
    new = file_id(folder / name) if made else FileId(1, 1, 1, 1)
    old = None
    if backup is not None:
        found = (folder / backup).exists()
        old = os.lstat(folder / backup) if found else folder.stat()  # a stand-in identity
    return {
        "destination": os.path.normpath(name),
        "stage": f".decoy-stage-{token}.{name}",
        "backup": backup,
        "mode": mode,
        "new": [new.dev, new.ino, new.size, new.mtime_ns],
        "old": None if old is None else [old.st_dev, old.st_ino],
    }


@posix
def test_publishes_every_staged_file_and_leaves_no_litter(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_bytes(b"old-a")
    targets = [_stage(tmp_path, "a.csv", b"new-a"), _stage(tmp_path, "b.csv", b"new-b")]

    publish_staged(targets, placing=lambda: None, journal=FolderJournal(tmp_path))

    assert (tmp_path / "a.csv").read_bytes() == b"new-a"
    assert (tmp_path / "b.csv").read_bytes() == b"new-b"
    assert _names(tmp_path) == ["a.csv", "b.csv"]


@posix
def test_at20_a_failed_second_replace_restores_all_three_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("a.csv", "b.csv"):
        (tmp_path / name).write_bytes(b"old-" + name.encode())
    targets = [_stage(tmp_path, n, b"new-" + n.encode()) for n in ("a.csv", "b.csv", "c.csv")]
    _fail_on_call(monkeypatch, 3)  # call 1 is the journal write

    with pytest.raises(AtomicWriteError):
        publish_staged(targets, placing=lambda: None, journal=FolderJournal(tmp_path))

    assert (tmp_path / "a.csv").read_bytes() == b"old-a.csv"
    assert (tmp_path / "b.csv").read_bytes() == b"old-b.csv"
    assert _names(tmp_path) == ["a.csv", "b.csv"]  # no backup, no journal, no new file


@posix
def test_at21_recovery_restores_replaced_removes_new_and_keeps_untouched(tmp_path: Path) -> None:
    journal = FolderJournal(tmp_path)
    (tmp_path / "a.csv").write_bytes(b"new-a")  # replaced; its old bytes are in the backup
    (tmp_path / ".a.csv.decoy-aaaaaaaaaaaa.bak").write_bytes(b"old-a")
    (tmp_path / "b.csv").write_bytes(b"new-b")  # created by the batch
    (tmp_path / "c.csv").write_bytes(b"old-c")  # never replaced: the backup is its second link
    os.link(tmp_path / "c.csv", tmp_path / ".c.csv.decoy-cccccccccccc.bak")
    entries = [
        _entry(tmp_path, "a.csv", ".a.csv.decoy-aaaaaaaaaaaa.bak"),
        _entry(tmp_path, "b.csv", None),
        _entry(tmp_path, "c.csv", ".c.csv.decoy-cccccccccccc.bak", made=False),
    ]
    (tmp_path / JOURNAL_NAME).write_text(_journal_text(entries), encoding="utf-8")

    _recover(journal)

    assert journal.rolled_back is True
    assert (tmp_path / "a.csv").read_bytes() == b"old-a"
    assert not (tmp_path / "b.csv").exists()
    assert (tmp_path / "c.csv").read_bytes() == b"old-c"
    assert _names(tmp_path) == ["a.csv", "c.csv"]


def _bad_journal(folder: Path, label: str) -> str:
    good = _entry(folder, "a.csv", None)
    rows = {
        "absolute": [{**good, "destination": str(folder / "a.csv")}],
        "parent_name": [{**good, "destination": "sub/../a.csv"}],
        "too_big": [good] * 40_000,
        "free_text": [{**good, "why": "disk"}],
        "stage_elsewhere": [{**good, "stage": ".decoy-stage-111111111111.b.csv"}],
        "backup_elsewhere": [_entry(folder, "a.csv", ".b.csv.decoy-aaaaaaaaaaaa.bak")],
        "wide_mode": [{**good, "mode": 0o4755}],
        "twice": [good, _entry(folder, "a.csv", None)],
    }
    if label == "schema_1":
        return json.dumps({"schema": 1, "entries": [good]})
    if label == "not_json":
        return "{"
    return _journal_text(rows[label])


@posix
@pytest.mark.parametrize(
    "label",
    [
        "absolute",
        "parent_name",
        "too_big",
        "free_text",
        "schema_1",
        "stage_elsewhere",
        "backup_elsewhere",
        "wide_mode",
        "twice",
        "not_json",
    ],
)
def test_at32_a_journal_the_reader_does_not_accept_changes_nothing(
    tmp_path: Path, label: str
) -> None:
    (tmp_path / "a.csv").write_bytes(b"keep")
    text = _bad_journal(tmp_path, label)
    (tmp_path / JOURNAL_NAME).write_text(text, encoding="utf-8")
    journal = FolderJournal(tmp_path)

    with pytest.raises(AtomicWriteError) as caught:
        _recover(journal)

    assert caught.value.code == _atomic.ATOMIC_BATCH_INVALID, label
    assert (tmp_path / "a.csv").read_bytes() == b"keep"
    assert (tmp_path / JOURNAL_NAME).read_text(encoding="utf-8") == text


@posix
def test_at34_the_folder_is_synced_after_the_journal_and_again_after_the_replaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, bool]] = []
    journal_path = tmp_path / JOURNAL_NAME
    real_sync, real_publish = _atomic.fsync_directory, _atomic._publish

    def sync(directory: Path) -> None:
        events.append(("sync", journal_path.exists()))
        real_sync(directory)

    def publish(*args: object, **kwargs: object) -> bool:
        events.append(("replace", journal_path.exists()))
        return real_publish(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    monkeypatch.setattr(_atomic, "_publish", publish)
    targets = [_stage(tmp_path, "a.csv", b"1"), _stage(tmp_path, "b.csv", b"2")]
    publish_staged(targets, placing=lambda: None, journal=FolderJournal(tmp_path))

    first = events.index(("replace", True))
    assert ("sync", True) in events[:first]  # journal, then the folder, then the first replace
    last_replace = max(i for i, e in enumerate(events) if e[0] == "replace")
    assert ("sync", True) in events[last_replace + 1 :]  # the folder again, journal still there
    assert events[-1] == ("sync", False)  # and once more after the journal is gone


_CRASH = """
import os, sys
from pathlib import Path
from decoy import _atomic
from decoy._atomic_batch import StagedTarget, publish_staged
from decoy.cli.io import _batch
from decoy.cli.io._batch import FolderJournal
folder = Path(sys.argv[1]); point = sys.argv[2]
targets = [StagedTarget(folder / "a.csv", folder / ".decoy-stage-111111111111.a.csv", 0o644),
           StagedTarget(folder / "b.csv", folder / ".decoy-stage-222222222222.b.csv", 0o644)]
def die(*a, **k):
    os._exit(9)
if point == "before_journal":
    _batch.write_journal_file = die
else:
    real = _atomic._publish
    def publish(tmp, target, bits, mode):
        if Path(target).name.endswith(".journal"):
            return real(tmp, target, bits, mode)
        die()
    _atomic._publish = publish
publish_staged(targets, placing=lambda: None, journal=FolderJournal(folder))
"""


@posix
@pytest.mark.parametrize("point", ["before_journal", "before_first_replace"])
def test_at34_a_crash_before_the_first_replace_is_rolled_back_by_the_next_batch(
    tmp_path: Path, point: str
) -> None:
    (tmp_path / "a.csv").write_bytes(b"old-a")
    (tmp_path / ".decoy-stage-111111111111.a.csv").write_bytes(b"new-a")
    (tmp_path / ".decoy-stage-222222222222.b.csv").write_bytes(b"new-b")

    died = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(_CRASH), str(tmp_path), point], check=False
    )
    assert died.returncode == 9
    assert (tmp_path / "a.csv").read_bytes() == b"old-a"  # nothing was replaced yet

    journal = FolderJournal(tmp_path)
    targets = [_stage(tmp_path, "a.csv", b"next-a")]
    publish_staged(targets, placing=lambda: None, journal=journal)

    assert journal.rolled_back is (point == "before_first_replace")
    assert (tmp_path / "a.csv").read_bytes() == b"next-a"
    assert not (tmp_path / "b.csv").exists()
    assert not (tmp_path / JOURNAL_NAME).exists()


@posix
@pytest.mark.parametrize(
    ("code", "state"),
    [
        (_atomic.ATOMIC_WRITE_FAILED, "nothing"),
        (_atomic.ATOMIC_BATCH_BUSY, "nothing"),
        (_atomic.ATOMIC_TARGET_BUSY, "nothing"),
        (_atomic.ATOMIC_TARGET_EXISTS, "nothing"),
        (_atomic.ATOMIC_BATCH_INVALID, "nothing"),
        (_atomic.ATOMIC_BAD_NAME, "nothing"),
        (_atomic.ATOMIC_ROLLBACK_INCOMPLETE, "nothing"),
        (_atomic.ATOMIC_SYNC_FAILED, "uncertain"),
    ],
)
def test_at28_each_batch_code_maps_to_one_receipt_state(code: str, state: str) -> None:
    assert receipt_for(AtomicWriteError(code)).state == state


@posix
def test_at28_an_incomplete_rollback_keeps_the_journal_for_the_next_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.csv").write_bytes(b"old-a")
    (tmp_path / "b.csv").write_bytes(b"old-b")
    targets = [_stage(tmp_path, "a.csv", b"new-a"), _stage(tmp_path, "b.csv", b"new-b")]
    _fail_on_call(monkeypatch, 3)  # call 1 is the journal write

    def no_restore(point: str, real: Path, backup: str | None) -> None:
        if point == "rollback_before_restore":
            raise OSError(errno.EIO, "cannot restore")

    monkeypatch.setattr(_atomic, "_fault", no_restore)
    with pytest.raises(AtomicWriteError) as caught:
        publish_staged(targets, placing=lambda: None, journal=FolderJournal(tmp_path))

    assert caught.value.code == _atomic.ATOMIC_ROLLBACK_INCOMPLETE
    assert (tmp_path / JOURNAL_NAME).exists()  # the next open finishes the undo
    monkeypatch.setattr(_atomic, "_fault", None)
    journal = FolderJournal(tmp_path)
    _recover(journal)
    assert (tmp_path / "a.csv").read_bytes() == b"old-a"
    assert not (tmp_path / JOURNAL_NAME).exists()


# --- AT-88: a host with no advisory lock --------------------------------------------------


@pytest.fixture
def no_flock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No `fcntl`: the folder lock is the external claim under a Decoy home in `tmp_path`."""
    home = tmp_path / "decoy-home"
    monkeypatch.setenv("DECOY_HOME", str(home))
    monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    return home


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def _claims(home: Path) -> list[Path]:
    return [p for p in home.rglob("*") if p.is_file()]


def test_at88a_a_failed_replace_is_undone_in_process_and_writes_no_journal(
    tmp_path: Path, no_flock: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _folder(tmp_path)
    (folder / "x.csv").write_bytes(b"old-x")
    (folder / "y.csv").write_bytes(b"old-y")
    targets = [_stage(folder, "x.csv", b"new-x"), _stage(folder, "y.csv", b"new-y")]
    _fail_on_call(monkeypatch, 2)

    with pytest.raises(AtomicWriteError):
        publish_staged(targets, placing=lambda: None, journal=None, claim_dir=claim_dir())

    assert (folder / "x.csv").read_bytes() == b"old-x"
    assert (folder / "y.csv").read_bytes() == b"old-y"
    assert _names(folder) == ["x.csv", "y.csv"]
    assert _claims(no_flock) == []  # the claim is released


def test_at88b_a_second_publisher_is_refused_before_any_replace_and_a_later_one_delivers(
    tmp_path: Path, no_flock: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _folder(tmp_path)
    (folder / "x.csv").write_bytes(b"pre-x")
    (folder / "y.csv").write_bytes(b"pre-y")
    real = _atomic._publish
    paused, resume = threading.Event(), threading.Event()
    calls = {"n": 0}

    def pausing(*args: object, **kwargs: object) -> bool:
        calls["n"] += 1
        if calls["n"] == 2 and threading.current_thread().name == "publisher-a":
            paused.set()
            assert resume.wait(10)
            raise OSError(errno.EIO, "fault")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", pausing)
    failures: list[BaseException] = []

    def publisher_a() -> None:
        targets = [_stage(folder, "x.csv", b"a-x"), _stage(folder, "y.csv", b"a-y")]
        try:
            publish_staged(targets, placing=lambda: None, journal=None, claim_dir=claim_dir())
        except AtomicWriteError as exc:
            failures.append(exc)

    worker = threading.Thread(target=publisher_a, name="publisher-a")
    worker.start()
    assert paused.wait(10)
    try:
        targets = [_stage(folder, "x.csv", b"b-x"), _stage(folder, "y.csv", b"b-y")]
        with pytest.raises(AtomicWriteError) as caught:
            publish_staged(targets, placing=lambda: None, journal=None, claim_dir=claim_dir())
        assert caught.value.code == _atomic.ATOMIC_BATCH_BUSY
    finally:
        resume.set()
        worker.join(10)

    assert len(failures) == 1  # A's second replace failed and A rolled back
    assert (folder / "x.csv").read_bytes() == b"pre-x"
    assert (folder / "y.csv").read_bytes() == b"pre-y"
    monkeypatch.setattr(_atomic, "_publish", real)
    publish_staged(
        [_stage(folder, "x.csv", b"c-x"), _stage(folder, "y.csv", b"c-y")],
        placing=lambda: None,
        journal=None,
        claim_dir=claim_dir(),
    )
    assert (folder / "x.csv").read_bytes() == b"c-x"
    assert (folder / "y.csv").read_bytes() == b"c-y"


def test_at88d_a_stale_claim_in_decoy_state_refuses_before_any_replace(
    tmp_path: Path, no_flock: Path
) -> None:
    folder = _folder(tmp_path)
    (folder / "x.csv").write_bytes(b"old-x")
    claim = _atomic_batch._claim_path(folder, claim_dir())
    claim.parent.mkdir(parents=True)
    claim.write_bytes(b"")

    with pytest.raises(AtomicWriteError) as caught:
        publish_staged(
            [_stage(folder, "x.csv", b"new-x")],
            placing=lambda: None,
            journal=None,
            claim_dir=claim_dir(),
        )

    assert caught.value.code == _atomic.ATOMIC_BATCH_BUSY
    assert (folder / "x.csv").read_bytes() == b"old-x"
    assert claim.exists()  # only the claimant removes a claim


@pytest.mark.parametrize("marker", [b"", b"decoy-batch-lock/1\nuser bytes\n"])
def test_at88e_g_a_user_file_named_like_a_lock_survives_every_outcome(
    tmp_path: Path, no_flock: Path, monkeypatch: pytest.MonkeyPatch, marker: bytes
) -> None:
    folder = _folder(tmp_path)
    user = folder / ".decoy-batch.lock"
    user.write_bytes(marker)
    publish_local_targets(
        [LocalTarget(folder / "x.csv", b"1"), LocalTarget(folder / "y.csv", b"2")],
        claim_dir=claim_dir(),
    )
    assert user.read_bytes() == marker

    _fail_on_call(monkeypatch, 2)
    with pytest.raises(AtomicWriteError):
        publish_local_targets(
            [LocalTarget(folder / "x.csv", b"3"), LocalTarget(folder / "y.csv", b"4")],
            claim_dir=claim_dir(),
        )
    assert user.read_bytes() == marker
    assert (folder / "x.csv").read_bytes() == b"1"

    claim = _atomic_batch._claim_path(folder, claim_dir())
    claim.parent.mkdir(parents=True, exist_ok=True)
    claim.write_bytes(b"")  # a stale claim
    claim.unlink()  # the operator removes it once every publisher has stopped
    assert user.read_bytes() == marker


def test_a_folder_inside_the_lock_directory_is_refused(tmp_path: Path, no_flock: Path) -> None:
    claim = _atomic_batch._claim_path(_folder(tmp_path), claim_dir())
    claim.parent.mkdir(parents=True)
    with pytest.raises(AtomicWriteError) as caught:
        publish_staged(
            [_stage(claim.parent, "x.csv", b"1")],
            placing=lambda: None,
            journal=None,
            claim_dir=claim_dir(),
        )
    assert caught.value.code == _atomic.ATOMIC_BATCH_INVALID
    assert not (claim.parent / "x.csv").exists()


@posix
def test_a_private_target_replacing_a_wide_file_ends_at_0600(tmp_path: Path) -> None:
    (tmp_path / "q.jsonl").write_bytes(b"old")
    (tmp_path / "q.jsonl").chmod(0o644)
    (tmp_path / "t.csv").write_bytes(b"old")
    (tmp_path / "t.csv").chmod(0o644)
    private = _stage(tmp_path, "q.jsonl", b"rows")
    private.staged.chmod(0o600)
    plain = _stage(tmp_path, "t.csv", b"new")
    publish_staged(
        [StagedTarget(private.path, private.staged, private.created, private=True), plain],
        placing=lambda: None,
        journal=FolderJournal(tmp_path),
    )
    assert (tmp_path / "q.jsonl").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "t.csv").stat().st_mode & 0o777 == 0o644  # a public output keeps its bits


@posix
def test_a_journal_owned_by_another_user_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.csv").write_bytes(b"keep")
    text = _journal_text([_entry(tmp_path, "a.csv", None)])
    (tmp_path / JOURNAL_NAME).write_text(text, encoding="utf-8")
    monkeypatch.setattr(os, "geteuid", lambda: tmp_path.stat().st_uid + 1)
    with pytest.raises(AtomicWriteError) as caught:
        _recover(FolderJournal(tmp_path))
    assert caught.value.code == _atomic.ATOMIC_BATCH_INVALID
    assert (tmp_path / "a.csv").read_bytes() == b"keep"


# --- the one record: what the writer journals, the reader takes back unchanged --------------


@posix
def test_every_record_the_batch_plans_round_trips_through_the_journal(tmp_path: Path) -> None:
    from decoy._atomic_batch import BatchEntry
    from decoy.cli.io._batch import decode, encode

    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "actual.csv").write_bytes(b"old")
    (tmp_path / "alias.csv").symlink_to(tmp_path / "actual.csv")
    long = "t" * 236 + ".csv"
    targets = [
        _stage(tmp_path, "a.csv", b"1"),
        _stage(sub, "a.csv", b"2"),
        _stage(tmp_path, long, b"3"),
        *[_stage(tmp_path, f"n{i:03d}.csv", b"4") for i in range(100)],
    ]
    real = _atomic.staged_destination(tmp_path / "alias.csv")
    alias_stage, created = create_stage(real)
    alias_stage.write_bytes(b"5")
    targets.append(StagedTarget(real, alias_stage, created))
    seen: list[list[BatchEntry]] = []
    journal = FolderJournal(tmp_path)
    real_begin = FolderJournal.begin

    def begin(self: FolderJournal, entries) -> None:
        seen.append(list(entries))
        real_begin(self, entries)
        assert decode((tmp_path / JOURNAL_NAME).read_bytes(), tmp_path) == list(entries)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FolderJournal, "begin", begin)
        publish_staged(targets, placing=lambda: None, journal=journal)

    (planned,) = seen
    assert decode(encode(planned, tmp_path), tmp_path) == planned
    assert {e.destination for e in planned} == {t.path for t in targets}
    assert all(e.stage.parent == e.destination.parent for e in planned)
    assert (tmp_path / "actual.csv").read_bytes() == b"5"
    assert (tmp_path / "alias.csv").is_symlink()
