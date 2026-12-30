"""`publish_local_targets`: a batch of local files published as one rollback unit (GEN-CLI C2)."""

from __future__ import annotations

import errno
import os
import stat
import sys
import threading
from pathlib import Path

import pytest

from decoy import _atomic, _private_file
from decoy._atomic import AtomicWriteError, WriteMode
from decoy._atomic_batch import LocalTarget, publish_local_targets

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits and directory locks")


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _fail_on_call(monkeypatch: pytest.MonkeyPatch, n: int) -> None:
    real = _atomic._publish
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> bool:
        calls["n"] += 1
        if calls["n"] == n:
            raise OSError(errno.EIO, "disk fault at /secret/path")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", flaky)


def test_publishes_every_target_in_order(tmp_path: Path) -> None:
    publish_local_targets(
        [
            LocalTarget(tmp_path / "a.json", b"snap", WriteMode.CREATE_ONCE, private=True),
            LocalTarget(tmp_path / "b.yaml", b"cfg", WriteMode.CREATE_ONCE),
        ]
    )

    assert (tmp_path / "a.json").read_bytes() == b"snap"
    assert (tmp_path / "b.yaml").read_bytes() == b"cfg"
    assert _names(tmp_path) == ["a.json", "b.yaml"]


@posix
def test_private_target_is_owner_only_and_overwrite_keeps_the_old_mode(tmp_path: Path) -> None:
    old = tmp_path / "b.yaml"
    old.write_bytes(b"old")
    old.chmod(0o640)

    publish_local_targets(
        [
            LocalTarget(tmp_path / "a.json", b"s", WriteMode.CREATE_ONCE, private=True),
            LocalTarget(old, b"new", WriteMode.REPLACE),
        ]
    )

    assert (tmp_path / "a.json").stat().st_mode & 0o777 == 0o600
    assert old.read_bytes() == b"new" and old.stat().st_mode & 0o777 == 0o640


@posix
def test_failure_on_the_second_replace_restores_old_bytes_and_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "a.json", tmp_path / "b.yaml"
    first.write_bytes(b"old-a")
    second.write_bytes(b"old-b")
    first.chmod(0o600)
    second.chmod(0o640)
    _fail_on_call(monkeypatch, 2)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets(
            [LocalTarget(first, b"new-a", private=True), LocalTarget(second, b"new-b")]
        )

    assert caught.value.code == _atomic.ATOMIC_WRITE_FAILED
    assert "/secret" not in str(caught.value)
    assert (first.read_bytes(), first.stat().st_mode & 0o777) == (b"old-a", 0o600)
    assert (second.read_bytes(), second.stat().st_mode & 0o777) == (b"old-b", 0o640)
    assert _names(tmp_path) == ["a.json", "b.yaml"]  # no staging or backup file


def test_failure_on_the_second_replace_removes_new_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_on_call(monkeypatch, 2)

    with pytest.raises(AtomicWriteError):
        publish_local_targets(
            [
                LocalTarget(tmp_path / "a.json", b"a", WriteMode.CREATE_ONCE),
                LocalTarget(tmp_path / "b.yaml", b"b", WriteMode.CREATE_ONCE),
            ]
        )

    assert _names(tmp_path) == []


def test_failure_on_the_first_replace_leaves_the_old_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.json").write_bytes(b"old-a")
    (tmp_path / "b.yaml").write_bytes(b"old-b")
    _fail_on_call(monkeypatch, 1)

    with pytest.raises(AtomicWriteError):
        publish_local_targets(
            [LocalTarget(tmp_path / "a.json", b"x"), LocalTarget(tmp_path / "b.yaml", b"y")]
        )

    assert (tmp_path / "a.json").read_bytes() == b"old-a"
    assert (tmp_path / "b.yaml").read_bytes() == b"old-b"
    assert _names(tmp_path) == ["a.json", "b.yaml"]


def test_a_create_only_target_that_appeared_is_refused_without_mutation(tmp_path: Path) -> None:
    (tmp_path / "b.yaml").write_bytes(b"someone else")

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets(
            [
                LocalTarget(tmp_path / "a.json", b"a", WriteMode.CREATE_ONCE),
                LocalTarget(tmp_path / "b.yaml", b"b", WriteMode.CREATE_ONCE),
            ]
        )

    assert caught.value.code == _atomic.ATOMIC_TARGET_EXISTS
    assert _names(tmp_path) == ["b.yaml"]
    assert (tmp_path / "b.yaml").read_bytes() == b"someone else"


def test_targets_in_two_folders_are_refused(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets(
            [LocalTarget(tmp_path / "a.json", b"a"), LocalTarget(tmp_path / "x" / "b.yaml", b"b")]
        )

    assert caught.value.code == _atomic.ATOMIC_BATCH_INVALID
    assert _names(tmp_path) == ["x"]


def test_a_bad_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(tmp_path / "..", b"a")])
    assert caught.value.code == _atomic.ATOMIC_BAD_NAME


@posix
def test_a_second_publisher_for_the_same_folder_is_refused_without_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pause the first publisher after its first replace; the second must not touch anything."""
    real = _atomic._publish
    paused, resume = threading.Event(), threading.Event()
    calls = {"n": 0}

    def pausing(*args: object, **kwargs: object) -> bool:
        out = real(*args, **kwargs)  # type: ignore[arg-type]
        calls["n"] += 1
        if calls["n"] == 1:
            paused.set()
            assert resume.wait(10)
        return out

    monkeypatch.setattr(_atomic, "_publish", pausing)
    failures: list[BaseException] = []

    def first() -> None:
        try:
            publish_local_targets(
                [
                    LocalTarget(tmp_path / "a.json", b"one-a"),
                    LocalTarget(tmp_path / "b.yaml", b"one-b"),
                ]
            )
        except BaseException as exc:
            failures.append(exc)

    worker = threading.Thread(target=first)
    worker.start()
    assert paused.wait(10)
    try:
        with pytest.raises(AtomicWriteError) as caught:
            publish_local_targets(
                [
                    LocalTarget(tmp_path / "a.json", b"two-a"),
                    LocalTarget(tmp_path / "b.yaml", b"two-b"),
                ]
            )
        assert caught.value.code == _atomic.ATOMIC_BATCH_BUSY
        assert (tmp_path / "a.json").read_bytes() == b"one-a"  # still the first publisher's
    finally:
        resume.set()
        worker.join(10)

    assert failures == []
    assert (tmp_path / "a.json").read_bytes() == b"one-a"
    assert (tmp_path / "b.yaml").read_bytes() == b"one-b"
    assert _names(tmp_path) == ["a.json", "b.yaml"]
    publish_local_targets([LocalTarget(tmp_path / "a.json", b"3")])  # the lock was released


def test_check_sees_the_staged_files_and_a_refusal_changes_nothing(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_bytes(b"old-a")
    seen: list[bytes] = []

    def refuse(staged: list[Path]) -> None:
        seen.extend(p.read_bytes() for p in staged)
        assert all(p.parent == tmp_path and p.name not in {"a.json", "b.yaml"} for p in staged)
        raise ValueError("no")

    with pytest.raises(ValueError):
        publish_local_targets(
            [
                LocalTarget(tmp_path / "a.json", b"new-a"),
                LocalTarget(tmp_path / "b.yaml", b"new-b"),
            ],
            check=refuse,
        )

    assert seen == [b"new-a", b"new-b"]
    assert (tmp_path / "a.json").read_bytes() == b"old-a"
    assert _names(tmp_path) == ["a.json"]


@posix
def test_an_interrupt_on_the_second_replace_restores_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "a.json", tmp_path / "b.yaml"
    first.write_bytes(b"old-a")
    second.write_bytes(b"old-b")
    first.chmod(0o600)
    second.chmod(0o640)
    real = _atomic._publish
    calls = {"n": 0}

    def interrupted(*args: object, **kwargs: object) -> bool:
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", interrupted)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets(
            [LocalTarget(first, b"new-a", private=True), LocalTarget(second, b"new-b")]
        )

    assert (first.read_bytes(), first.stat().st_mode & 0o777) == (b"old-a", 0o600)
    assert (second.read_bytes(), second.stat().st_mode & 0o777) == (b"old-b", 0o640)
    assert _names(tmp_path) == ["a.json", "b.yaml"]
    publish_local_targets([LocalTarget(first, b"again")])  # the lock was released


@posix
def test_a_failed_rollback_keeps_the_backup_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "a.json", tmp_path / "b.yaml"
    first.write_bytes(b"old-a")
    second.write_bytes(b"old-b")
    _fail_on_call(monkeypatch, 2)
    real_replace = os.replace

    def replace(src: str, dst: str) -> None:
        # The publish replaces use temp names; the rollback moves a `.bak` back.
        if str(src).endswith(".bak"):
            raise OSError(errno.EIO, "cannot restore /secret/path")
        real_replace(src, dst)

    monkeypatch.setattr(_atomic.os, "replace", replace)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    err = caught.value
    assert err.code == _atomic.ATOMIC_ROLLBACK_INCOMPLETE
    assert "/secret" not in str(err)
    backups = [n for n in _names(tmp_path) if n.endswith(".bak")]
    assert len(backups) == 1 and err.kept == tuple(backups)
    assert (tmp_path / backups[0]).read_bytes() == b"old-a"  # the old bytes survive


@posix
def test_a_lock_failure_that_is_not_contention_is_a_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_fd: int, _op: int) -> None:
        raise OSError(errno.ENOLCK, "no locks")

    monkeypatch.setattr(_private_file.fcntl, "flock", refuse)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(tmp_path / "a.json", b"a")])

    assert caught.value.code == _atomic.ATOMIC_WRITE_FAILED
    assert caught.value.errno == errno.ENOLCK
    assert _names(tmp_path) == []


@posix
def test_a_failed_removal_of_a_new_target_is_reported_not_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "a.json", tmp_path / "b.yaml"
    _fail_on_call(monkeypatch, 2)
    real_unlink = os.unlink

    def unlink(path: str, *args: object, **kwargs: object) -> None:
        if str(path).endswith("a.json"):
            raise OSError(errno.EIO, "cannot remove /secret/path")
        real_unlink(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic.os, "unlink", unlink)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    err = caught.value
    assert err.code == _atomic.ATOMIC_ROLLBACK_INCOMPLETE
    assert err.left == ("a.json",) and err.kept == ()
    assert "/secret" not in str(err)
    assert first.read_bytes() == b"new-a" and not second.exists()


def test_the_batch_module_imports_first_in_a_fresh_interpreter() -> None:
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-I", "-c", "import decoy._atomic_batch"], capture_output=True
    )
    assert done.returncode == 0, done.stderr.decode()


def _old_pair(folder: Path) -> tuple[Path, Path]:
    first, second = folder / "a.json", folder / "b.yaml"
    first.write_bytes(b"old-a")
    second.write_bytes(b"old-b")
    return first, second


@posix
def test_an_interrupt_right_after_a_replace_still_restores_that_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    real = _atomic._publish

    def interrupted_after(*args: object, **kwargs: object) -> bool:
        real(*args, **kwargs)  # type: ignore[arg-type]
        raise KeyboardInterrupt

    monkeypatch.setattr(_atomic, "_publish", interrupted_after)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    assert (first.read_bytes(), second.read_bytes()) == (b"old-a", b"old-b")
    assert _names(tmp_path) == ["a.json", "b.yaml"]


@posix
def test_an_interrupt_inside_the_rollback_deletes_no_backup_it_did_not_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    _fail_on_call(monkeypatch, 2)
    real_replace = os.replace

    def interrupted(src: str | Path, dst: str | Path) -> None:
        if str(src).endswith(".bak"):
            raise KeyboardInterrupt
        real_replace(src, dst)

    monkeypatch.setattr(_atomic.os, "replace", interrupted)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    monkeypatch.undo()
    backups = [p for p in tmp_path.iterdir() if p.name.endswith(".bak")]
    assert any(p.read_bytes() == b"old-a" for p in backups)


@posix
def test_a_create_once_target_that_exists_refuses_before_anything_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    before = (_names(tmp_path), first.stat().st_ctime_ns)
    calls: list[object] = []
    real = _atomic._publish

    def spy(*args: object, **kwargs: object) -> bool:
        calls.append(args)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", spy)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets(
            [LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b", WriteMode.CREATE_ONCE)]
        )

    assert caught.value.code == _atomic.ATOMIC_TARGET_EXISTS
    assert calls == []
    assert (_names(tmp_path), first.stat().st_ctime_ns) == before
    assert first.read_bytes() == b"old-a"


def test_a_target_held_open_is_reported_as_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def held(*args: object, **kwargs: object) -> bool:
        raise _atomic._TargetHeld(errno.EACCES, "held")

    monkeypatch.setattr(_atomic, "_publish", held)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(tmp_path / "a.json", b"a")])

    assert caught.value.code == _atomic.ATOMIC_TARGET_BUSY
    assert _names(tmp_path) == []


@posix
def test_an_interrupt_right_after_the_backup_link_leaves_no_bak_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _second = _old_pair(tmp_path)
    real_link = os.link

    def interrupted_after(src: str | Path, dst: str | Path) -> None:
        real_link(src, dst)
        raise KeyboardInterrupt

    monkeypatch.setattr(_atomic.os, "link", interrupted_after)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets([LocalTarget(first, b"new-a")])

    assert _names(tmp_path) == ["a.json", "b.yaml"]
    assert first.read_bytes() == b"old-a"


@posix
def test_a_second_interrupt_does_not_chain_the_first_faults_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    _fail_on_call(monkeypatch, 2)
    real_replace = os.replace

    def interrupted(src: str | Path, dst: str | Path) -> None:
        if str(src).endswith(".bak"):
            raise KeyboardInterrupt
        real_replace(src, dst)

    monkeypatch.setattr(_atomic.os, "replace", interrupted)

    with pytest.raises(KeyboardInterrupt) as caught:
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    assert caught.value.__context__ is None


def _hook(monkeypatch: pytest.MonkeyPatch, point: str, action: object) -> None:
    def fault(name: str, target: Path, backup: str | None) -> None:
        if name == point:
            action(target, backup)  # type: ignore[operator]

    monkeypatch.setattr(_atomic, "_fault", fault)


def _baks(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir() if p.name.endswith(".bak")]


@posix
def test_at63_a_link_that_hits_an_existing_name_deletes_nothing_it_does_not_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    sentinel: list[Path] = []

    def plant(_target: Path, backup: str | None) -> None:
        assert backup is not None
        Path(backup).write_bytes(b"sentinel")
        sentinel.append(Path(backup))

    _hook(monkeypatch, "backup_link_before", plant)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    assert caught.value.code == _atomic.ATOMIC_WRITE_FAILED
    assert (first.read_bytes(), second.read_bytes()) == (b"old-a", b"old-b")
    assert [p.read_bytes() for p in sentinel] == [b"sentinel"]
    assert _names(tmp_path) == sorted(["a.json", "b.yaml", sentinel[0].name])


@posix
def test_at64_an_interrupt_after_the_samefile_check_leaves_no_bak_beside_an_unchanged_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    _fail_on_call(monkeypatch, 1)

    def interrupt(_target: Path, _backup: str | None) -> None:
        raise KeyboardInterrupt

    _hook(monkeypatch, "rollback_samefile_checked", interrupt)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    assert (first.read_bytes(), second.read_bytes()) == (b"old-a", b"old-b")
    assert _baks(tmp_path) == []


@posix
def test_at65_an_interrupt_before_a_restore_keeps_the_value_bearing_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    _fail_on_call(monkeypatch, 2)

    def interrupt(_target: Path, _backup: str | None) -> None:
        raise KeyboardInterrupt

    _hook(monkeypatch, "rollback_before_restore", interrupt)

    with pytest.raises(KeyboardInterrupt):
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    assert first.read_bytes() == b"new-a"
    assert [p.read_bytes() for p in _baks(tmp_path)] == [b"old-a"]


@posix
def test_an_interrupt_while_deleting_one_backup_still_settles_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    real_unlink = os.unlink
    hit: list[str] = []

    def unlink(path: str, *args: object, **kwargs: object) -> None:
        real_unlink(path, *args, **kwargs)  # type: ignore[arg-type]
        if str(path).endswith(".bak") and not hit:
            hit.append(str(path))
            raise KeyboardInterrupt

    def refuse(_staged: list[Path]) -> None:
        raise RuntimeError("stop before any replace")

    monkeypatch.setattr(os, "unlink", unlink)

    with pytest.raises(KeyboardInterrupt) as caught:
        publish_local_targets(
            [LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")], check=refuse
        )

    assert caught.value.__context__ is None
    monkeypatch.undo()
    assert (first.read_bytes(), second.read_bytes()) == (b"old-a", b"old-b")
    assert _baks(tmp_path) == []


@posix
def test_an_interrupt_while_deleting_a_staged_temp_still_settles_backups_and_temps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    real_unlink = os.unlink
    hit: list[str] = []

    def unlink(path: str, *args: object, **kwargs: object) -> None:
        real_unlink(path, *args, **kwargs)  # type: ignore[arg-type]
        if not str(path).endswith(".bak") and not hit:
            hit.append(str(path))
            raise KeyboardInterrupt

    def refuse(_staged: list[Path]) -> None:
        raise RuntimeError("stop before any replace")

    monkeypatch.setattr(os, "unlink", unlink)

    with pytest.raises(KeyboardInterrupt) as caught:
        publish_local_targets(
            [LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")], check=refuse
        )

    assert hit
    assert caught.value.__context__ is None
    monkeypatch.undo()
    assert (first.read_bytes(), second.read_bytes()) == (b"old-a", b"old-b")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.json", "b.yaml"]


@posix
def test_a_backup_that_cannot_be_deleted_after_a_commit_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _old_pair(tmp_path)
    real_unlink = os.unlink

    def unlink(path: str, *args: object, **kwargs: object) -> None:
        if str(path).endswith(".bak"):
            raise OSError(errno.EIO, "cannot remove /secret/path")
        real_unlink(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "unlink", unlink)

    with pytest.raises(AtomicWriteError) as caught:
        publish_local_targets([LocalTarget(first, b"new-a"), LocalTarget(second, b"new-b")])

    monkeypatch.undo()
    err = caught.value
    assert err.code == _atomic.ATOMIC_ROLLBACK_INCOMPLETE
    assert "/secret" not in str(err)
    assert sorted(err.kept) == sorted(p.name for p in _baks(tmp_path)) and len(err.kept) == 2
    assert (first.read_bytes(), second.read_bytes()) == (b"new-a", b"new-b")


def test_a_staged_file_is_owner_only_until_its_data_is_synced(tmp_path, monkeypatch) -> None:
    """The sync of a large file takes long; a process ended there leaves no readable file."""
    if sys.platform == "win32":
        pytest.skip("no mode bits")
    seen: list[int] = []
    real = os.fsync

    def recording(fd: int) -> None:
        found = os.fstat(fd)
        if stat.S_ISREG(found.st_mode):
            seen.append(stat.S_IMODE(found.st_mode))
        real(fd)

    monkeypatch.setattr(os, "fsync", recording)
    with _atomic.staged_local_target(tmp_path / "out.csv") as staged:
        staged.write_bytes(b"a\n1\n")

    assert seen[0] == 0o600
    (tmp_path / "control").touch()  # a new file under this umask
    assert (tmp_path / "out.csv").stat().st_mode == (tmp_path / "control").stat().st_mode


@pytest.mark.parametrize("step", ["fsync", "write"])
@pytest.mark.parametrize("which", [1, 2], ids=["first-file", "second-file"])
def test_an_interrupt_while_staging_a_batch_leaves_nothing(
    tmp_path, monkeypatch, step: str, which: int
) -> None:
    calls = {"n": 0}
    real_open = open

    def stop(*_args: object) -> None:
        raise KeyboardInterrupt

    def nth(target):
        def call(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == which:
                stop()
            return target(*args, **kwargs)

        return call

    if step == "fsync":
        monkeypatch.setattr(os, "fsync", nth(os.fsync))
    else:

        def opening(*args, **kwargs):
            handle = real_open(*args, **kwargs)
            handle.write = nth(handle.write)
            return handle

        monkeypatch.setattr("builtins.open", opening)

    targets = [
        LocalTarget(tmp_path / "a.json", b"a", WriteMode.REPLACE, private=True),
        LocalTarget(tmp_path / "b.yaml", b"b", WriteMode.REPLACE, private=True),
    ]
    with pytest.raises(KeyboardInterrupt):
        publish_local_targets(targets)

    assert sorted(p.name for p in tmp_path.iterdir()) == []


@pytest.mark.parametrize("umask", [0o022, 0o777])
def test_a_private_empty_file_is_owner_only_whatever_the_umask(tmp_path, umask: int) -> None:
    if sys.platform == "win32":
        pytest.skip("no mode bits")
    path = tmp_path / "snapshot.parquet"
    previous = os.umask(umask)
    try:
        for _again in range(2):  # a table named twice makes the file twice
            _private_file.create_private_empty(path)
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            path.write_bytes(b"rows")
    finally:
        os.umask(previous)


@pytest.mark.parametrize("files", [1, 2], ids=["one", "batch"])
def test_a_refusing_commit_gate_keeps_the_old_files(tmp_path, monkeypatch, files: int) -> None:
    names = ["a.json", "b.yaml"][:files]
    for name in names:
        (tmp_path / name).write_text("old", encoding="utf-8")

    def refuse() -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(_atomic, "commit_gate", refuse)
    targets = [LocalTarget(tmp_path / name, b"new", WriteMode.REPLACE) for name in names]

    with pytest.raises(KeyboardInterrupt):
        if files == 1:
            with _atomic.staged_local_target(tmp_path / names[0]) as staged:
                staged.write_bytes(b"new")
        else:
            publish_local_targets(targets)

    assert sorted(p.name for p in tmp_path.iterdir()) == names
    assert {(tmp_path / name).read_text(encoding="utf-8") for name in names} == {"old"}
