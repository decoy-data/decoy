"""R1 of plan 1.1b: `durable_copy` and the public `folder_lock` that the resume store uses.

AT-L1 (row plan f23-resume, section 7): a second opener fails at once, and the strict form
refuses to run unlocked where the platform has no advisory lock.
"""

from __future__ import annotations

import errno
import os
import stat
import threading
from pathlib import Path

import pytest

from decoy import _atomic, _private_file
from decoy._atomic import AtomicWriteError, WriteMode, durable_copy
from decoy._atomic_batch import folder_lock, folder_lock_available

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits and directory locks")


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    stage = tmp_path / "stage"
    store = tmp_path / "store"
    stage.mkdir()
    store.mkdir()
    (stage / "t.parquet").write_bytes(b"new-bytes")
    return stage / "t.parquet", store / "t.parquet"


def test_replace_copies_the_bytes_and_leaves_the_source(pair: tuple[Path, Path]) -> None:
    source, target = pair

    assert durable_copy(source, target, WriteMode.REPLACE) is True

    assert target.read_bytes() == b"new-bytes"
    assert source.read_bytes() == b"new-bytes"
    assert os.stat(source).st_nlink == 1  # a copy, never a link into the stage
    assert _names(target.parent) == ["t.parquet"]


def test_replace_overwrites_an_earlier_copy(pair: tuple[Path, Path]) -> None:
    source, target = pair
    target.write_bytes(b"old")

    assert durable_copy(source, target, WriteMode.REPLACE) is True

    assert target.read_bytes() == b"new-bytes"
    assert _names(target.parent) == ["t.parquet"]


@posix
def test_the_copy_is_owner_only(pair: tuple[Path, Path]) -> None:
    source, target = pair
    source.chmod(0o644)

    durable_copy(source, target, WriteMode.REPLACE)

    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_create_only_publishes_a_new_name(pair: tuple[Path, Path]) -> None:
    source, target = pair

    assert durable_copy(source, target, WriteMode.CREATE_ONCE) is True

    assert target.read_bytes() == b"new-bytes"
    assert _names(target.parent) == ["t.parquet"]


def test_create_only_fails_closed_when_the_target_exists(pair: tuple[Path, Path]) -> None:
    source, target = pair
    target.write_bytes(b"kept")

    assert durable_copy(source, target, WriteMode.CREATE_ONCE) is False

    assert target.read_bytes() == b"kept"
    assert _names(target.parent) == ["t.parquet"]


def test_create_only_has_no_window_between_the_check_and_the_publish(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another writer lands the name after the temp is synced and before the publish."""
    source, target = pair
    real_fsync = os.fsync

    def plant_then_sync(fd: int) -> None:
        real_fsync(fd)
        if not target.exists():
            target.write_bytes(b"other writer")

    monkeypatch.setattr(_atomic.os, "fsync", plant_then_sync)

    assert durable_copy(source, target, WriteMode.CREATE_ONCE) is False

    assert target.read_bytes() == b"other writer"
    assert _names(target.parent) == ["t.parquet"]


@posix
def test_create_only_on_a_mount_with_no_hard_links_refuses(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = pair

    def no_links(src: str, dst: Path) -> None:
        raise OSError(errno.EPERM, "no links at /secret/path")

    monkeypatch.setattr(_atomic.os, "link", no_links)

    with pytest.raises(AtomicWriteError) as caught:
        durable_copy(source, target, WriteMode.CREATE_ONCE)

    assert caught.value.code == _atomic.ATOMIC_NOCLOBBER_UNSUPPORTED
    assert "/secret" not in str(caught.value)
    assert _names(target.parent) == []


def _record_syncs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    events: list[str] = []
    real_fsync = os.fsync
    real_replace = os.replace

    def fsync(fd: int) -> None:
        events.append("sync-folder" if stat.S_ISDIR(os.fstat(fd).st_mode) else "sync-file")
        real_fsync(fd)

    def replace(src: str | Path, dst: str | Path) -> None:
        events.append("publish")
        real_replace(src, dst)

    monkeypatch.setattr(_atomic.os, "fsync", fsync)
    monkeypatch.setattr(_atomic.os, "replace", replace)
    return events


@posix
def test_the_file_is_synced_before_the_publish_and_the_folder_after(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = pair
    events = _record_syncs(monkeypatch)

    durable_copy(source, target, WriteMode.REPLACE)

    assert events == ["sync-file", "publish", "sync-folder"]


@posix
def test_create_only_syncs_the_file_before_and_the_folder_after(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = pair
    events = _record_syncs(monkeypatch)

    durable_copy(source, target, WriteMode.CREATE_ONCE)

    assert events == ["sync-file", "sync-folder"]


def test_a_missing_source_leaves_the_target_and_no_temp_and_names_no_path(
    tmp_path: Path,
) -> None:
    target = tmp_path / "t.parquet"
    target.write_bytes(b"old")

    with pytest.raises(AtomicWriteError) as caught:
        durable_copy(tmp_path / "secret-name.parquet", target, WriteMode.REPLACE)

    assert caught.value.code == _atomic.ATOMIC_WRITE_FAILED
    assert caught.value.errno == errno.ENOENT
    assert "secret-name" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert target.read_bytes() == b"old"
    assert _names(tmp_path) == ["t.parquet"]


def test_a_failed_sync_of_the_folder_is_reported_with_its_own_code(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target = pair

    def broken(directory: Path) -> None:
        raise OSError(errno.EIO, "fault at /secret/path")

    monkeypatch.setattr(_atomic, "fsync_directory", broken)

    with pytest.raises(AtomicWriteError) as caught:
        durable_copy(source, target, WriteMode.REPLACE)

    assert caught.value.code == _atomic.ATOMIC_SYNC_FAILED


@pytest.mark.parametrize("name", [".."])
def test_a_target_name_must_be_one_safe_component(tmp_path: Path, name: str) -> None:
    source = tmp_path / "s"
    source.write_bytes(b"x")

    with pytest.raises(AtomicWriteError) as caught:
        durable_copy(source, tmp_path / name, WriteMode.REPLACE)

    assert caught.value.code == _atomic.ATOMIC_BAD_NAME


# AT-L1: the lock.


def _opens_at_once(folder: Path, *, require_available: bool = False) -> str:
    """Try the lock on a thread with a 5 s limit; return "held", "busy" or "hung"."""
    result: list[str] = []

    def attempt() -> None:
        try:
            with folder_lock(folder, require_available=require_available):
                result.append("held")
        except AtomicWriteError as exc:
            result.append("busy" if exc.code == _atomic.ATOMIC_BATCH_BUSY else exc.code)

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(5)
    return result[0] if result else "hung"


@posix
def test_at_l1_a_second_opener_fails_at_once(tmp_path: Path) -> None:
    with folder_lock(tmp_path):
        assert _opens_at_once(tmp_path) == "busy"
        assert _opens_at_once(tmp_path, require_available=True) == "busy"


@posix
def test_at_l1_the_lock_frees_when_the_holder_leaves_and_leaves_no_file(tmp_path: Path) -> None:
    with folder_lock(tmp_path):
        pass

    assert _opens_at_once(tmp_path) == "held"
    assert _names(tmp_path) == []


@posix
def test_at_l1_the_lock_frees_when_the_holder_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError), folder_lock(tmp_path):
        raise RuntimeError

    assert _opens_at_once(tmp_path) == "held"


def _without_advisory_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_private_file, "fcntl", None)


def test_at_l1_the_strict_lock_refuses_where_there_is_no_advisory_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _without_advisory_lock(monkeypatch)
    entered: list[str] = []

    assert folder_lock_available() is False
    with pytest.raises(AtomicWriteError) as caught, folder_lock(tmp_path, require_available=True):
        entered.append("unlocked body")

    assert caught.value.code == _atomic.ATOMIC_LOCK_UNAVAILABLE
    assert entered == []
    assert _names(tmp_path) == []


@posix
def test_at_l1_availability_is_true_where_flock_exists() -> None:
    assert folder_lock_available() is True


@posix
def test_at_l1_the_strict_lock_is_the_ordinary_lock_where_it_exists(tmp_path: Path) -> None:
    with folder_lock(tmp_path, require_available=True):
        assert _opens_at_once(tmp_path, require_available=True) == "busy"
