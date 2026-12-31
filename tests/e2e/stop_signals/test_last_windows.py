"""A first stop that arrives while something is already being cleaned up or reported after an
ordinary failure.

Where no file or pipe shows the moment, the test raises the signal itself inside `handled`."""

from __future__ import annotations

import errno
import os
import signal
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from decoy import _atomic, _atomic_batch
from decoy.__main__ import app
from decoy._atomic_batch import LocalTarget, publish_local_targets
from decoy.cli.run import _flow, _prepare, _sample
from decoy.ui import stop_signals


@pytest.fixture(autouse=True)
def default_signals():
    """The dispositions of a fresh process, whatever the test runner had."""
    wanted = {signal.SIGTERM: signal.SIG_DFL, signal.SIGINT: signal.default_int_handler}
    before = {signum: signal.signal(signum, handler) for signum, handler in wanted.items()}
    yield
    for signum, handler in before.items():
        signal.signal(signum, handler)


def _stop_then(real, ending: str = ""):
    """`real`, with a SIGTERM just before its first call, or before the first call on a file
    that is there and ends in `ending`."""
    sent: list[bool] = []

    def stopped(*args, **kwargs):
        there = not ending or (str(args[0]).endswith(ending) and Path(args[0]).exists())
        if not sent and there:
            sent.append(True)
            signal.raise_signal(signal.SIGTERM)
        return real(*args, **kwargs)

    return stopped


def _exit_of(work) -> int:
    """The exit of `work` under the stop handler. It drops the recorded signal as the process
    entry does, so a later run in this process does not read it."""
    try:
        with pytest.raises(SystemExit) as ended, stop_signals.handled():
            work()
    finally:
        stop_signals.forget()
    return ended.value.code


@pytest.mark.parametrize(
    ("module", "name", "ending"),
    [(_atomic, "restore_file", ""), (_atomic_batch, "_unlink_quietly", ".tmp")],
    ids=["rollback", "temp"],
)
def test_a_stop_while_a_batch_is_undone_leaves_the_old_files(
    tmp_path, monkeypatch, module, name, ending
) -> None:
    names = ["a.json", "b.yaml"]
    for each in names:
        (tmp_path / each).write_text("old", encoding="utf-8")
    replaced: list[str] = []
    real_publish = _atomic._publish

    def second_fails(*args):
        if replaced:
            raise OSError(errno.EIO, "made to fail")
        replaced.append("first")
        return real_publish(*args)

    monkeypatch.setattr(_atomic, "_publish", second_fails)
    monkeypatch.setattr(module, name, _stop_then(getattr(module, name), ending))
    targets = [LocalTarget(tmp_path / each, b"new") for each in names]

    assert _exit_of(lambda: publish_local_targets(targets)) == 143

    assert sorted(p.name for p in tmp_path.iterdir()) == names
    assert [(tmp_path / each).read_text(encoding="utf-8") for each in names] == ["old", "old"]


def test_a_stop_while_a_sample_is_deleted_lets_the_delete_finish(tmp_path) -> None:
    folder = tmp_path / "sample"
    folder.mkdir()
    deleted: list[bool] = []

    def delete(path):
        signal.raise_signal(signal.SIGTERM)
        path.rmdir()
        deleted.append(True)
        return SimpleNamespace(skipped=[])

    ctx = SimpleNamespace(_sample_library=SimpleNamespace(delete_scratch=delete), _scratch=folder)

    assert _exit_of(lambda: _sample.discard_scratch(ctx)) == 143

    assert deleted and ctx._scratch is None


def test_the_clean_up_warning_is_written_when_a_further_signal_ends_the_process() -> None:
    seen: list[object] = []

    def stopped(_ctx) -> None:
        signal.raise_signal(signal.SIGTERM)

    def warned(_ctx) -> None:
        seen.append(stop_signals._writing)

    ctx = mock.MagicMock(all_=False)
    with (
        mock.patch.multiple(_flow, _phases=stopped, _bind_pipeline=mock.DEFAULT),
        mock.patch.object(_flow._errors, "interrupted"),
        mock.patch.object(_flow._deliver, "show_cleanup", warned),
    ):
        assert _exit_of(lambda: _flow.execute(ctx)) == 143

    assert seen == [True]


@pytest.mark.parametrize("code", [errno.ENOLCK, errno.EOPNOTSUPP], ids=["nolck", "notsupp"])
def test_a_temp_folder_without_directory_locks_still_takes_the_snapshot(code) -> None:
    def no_locks(*_args):
        raise OSError(code, os.strerror(code))

    with mock.patch("fcntl.flock", no_locks), stop_signals.cleanup_scopes() as scopes:
        folder = _prepare._snapshot_folder(scopes)
        assert folder.is_dir() and stat.S_IMODE(folder.stat().st_mode) == 0o700
        (folder / "t.parquet").write_bytes(b"rows")

    assert not folder.exists()


def test_another_lock_fault_is_still_an_error() -> None:
    fault = OSError(errno.EIO, "made to fail")

    with mock.patch("fcntl.flock", side_effect=fault), pytest.raises(OSError) as raised:
        with stop_signals.cleanup_scopes() as scopes:
            _prepare._snapshot_folder(scopes)

    assert raised.value.errno == errno.EIO


def test_the_stop_is_forgotten_once_the_process_run_is_over() -> None:
    def stopped(*_args, **_kwargs):
        signal.raise_signal(signal.SIGTERM)

    with mock.patch("typer.Typer.__call__", stopped), pytest.raises(SystemExit) as ended:
        app()

    assert ended.value.code == 143
    assert stop_signals.received() is None


def test_tokenize_ends_its_clean_up_after_a_failure_that_a_stop_arrives_in(project, cli) -> None:
    (project.root / "k.yaml").write_text(
        "version: 2\n"
        "global_settings: {mask_secret_ref: 'env:QA_SECRET'}\n"
        "sources: {t: {type: file, format: csv, has_header: true, path: data.csv}}\n"
        "tables: [{name: t, columns: [{name: a, strategy: tokenize, namespace: n}]}]\n"
        "targets: {t: {type: file, format: csv, path: t.csv}}\n",
        encoding="utf-8",
    )
    holds = [
        {"target": "decoy_engine:run_pipeline", "fail": True, "label": "-"},
        {"target": "decoy.cli.io._layout:RunLayout.abandon", "when": "before", "label": "undo"},
    ]
    running = cli(["tokenize", "k.yaml", "--vault", "vault.db"], holds)
    running.held("undo")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    assert not (project.root / "vault.db").exists()
    assert project.scratch() == []
