"""AT-4 install and identity part of PERF-GUIDE (S3a-1).

`verified_install` and `identity_matches` are the two pieces the smoke recorder and the benchmark
release run share. The smoke and recorder suites prove the old behavior is unchanged; these tests
prove the shared pieces themselves.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from packaging_tools import _verified_install as vi
from packaging_tools import candidate as cand
from packaging_tools import smoke_install as smoke

ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "record_smoke_for_s3a1", ROOT / "scripts" / "release" / "record_smoke.py"
)
record_smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(record_smoke)

SUMS = "c" * 64
RECORD = {
    "schema": cand.SCHEMA,
    "cli_version": "1.0.0",
    "cli_sha": "a" * 40,
    "engine_tag": "v0.28.5",
    "engine_commit": "b" * 40,
    "sha256sums_sha256": SUMS,
}


def _same(**changes: str) -> dict[str, str]:
    fields = {"cli_version": "1.0.0", "engine_version": "0.28.5", "sha256sums_sha256": SUMS}
    return {**fields, **changes}


# identity_matches ------------------------------------------------------------------------


def test_identity_matches_the_candidate_it_names() -> None:
    assert cand.identity_matches(RECORD, **_same())


@pytest.mark.parametrize(
    "change",
    [
        {"cli_version": "1.0.1"},
        {"cli_version": "1.0.0+local"},
        {"cli_version": " 1.0.0"},
        {"sha256sums_sha256": "d" * 64},
        {"engine_version": "0.28.4"},
        {"engine_version": "v0.28.5"},
        {"engine_version": ""},
    ],
    ids=["patch", "build-suffix", "space", "sums", "engine", "double-v", "empty-engine"],
)
def test_identity_refuses_any_one_differing_field(change: dict[str, str]) -> None:
    assert not cand.identity_matches(RECORD, **_same(**change))


def test_the_recorder_decides_identity_through_identity_matches(monkeypatch) -> None:
    summary = {"cli_version": "9.9.9", "engine_version": "0.0.1", "sha256sums_sha256": "e" * 64}
    monkeypatch.setattr(record_smoke, "identity_matches", lambda record, **kw: True)
    record_smoke.check_match(summary, RECORD)  # the shared rule said yes
    monkeypatch.setattr(record_smoke, "identity_matches", lambda record, **kw: False)
    with pytest.raises(record_smoke.Refused) as refused:
        record_smoke.check_match({**summary, "cli_version": "1.0.0"}, RECORD)
    assert refused.value.code == "smoke_candidate_mismatch"


def test_a_candidate_record_without_schema_is_refused(tmp_path: Path) -> None:
    record = {k: v for k, v in RECORD.items() if k != "schema"}
    path = tmp_path / "candidate.json"
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="candidate_fields"):
        cand.read_candidate(path)
    path.write_text(json.dumps(RECORD))
    assert cand.read_candidate(path) == RECORD


# verified_install ------------------------------------------------------------------------


class _Fake:
    """Stands in for VerifiedInstall: records the step order and fails or raises on request."""

    def __init__(self, root: Path, fail: str | None = None, boom: str | None = None) -> None:
        self.root = root
        self.ran: list[str] = []
        self._fail = fail
        self._boom = boom
        for step in cand.INSTALL_STEPS:
            setattr(self, step, self._step(step))

    def _step(self, name: str) -> Callable[[], None]:
        def run() -> None:
            self.ran.append(name)
            (self.root / name).write_text("x")
            if name == self._fail:
                raise vi.StepFailed("smoke_install_failed")
            if name == self._boom:
                raise KeyError("secret-looking text")

        return run


def test_verified_install_is_the_module_the_smoke_uses() -> None:
    assert smoke.verified_install is vi.verified_install
    assert smoke._Candidate.__mro__[1] is vi.VerifiedInstall
    assert cand.SMOKE_STEPS[: len(cand.INSTALL_STEPS)] == cand.INSTALL_STEPS
    assert vi.INSTALL_STEPS is cand.INSTALL_STEPS


def test_all_steps_pass_in_order_and_the_root_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    fake = _Fake(root)
    steps: dict[str, str] = {}
    with vi.verified_install(fake, steps) as ok:
        assert ok is True
        assert root.exists()
    assert fake.ran == list(cand.INSTALL_STEPS)
    assert steps == {**dict.fromkeys(cand.INSTALL_STEPS, "pass"), "cleanup": "pass"}
    assert not root.exists()


def test_a_failed_step_stops_the_run_and_still_removes_the_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    fake = _Fake(root, fail="installer_key")
    steps: dict[str, str] = {}
    with vi.verified_install(fake, steps) as ok:
        assert ok is False
    assert fake.ran == ["candidate", "version_document", "installer_key"]
    assert steps == {
        "candidate": "pass",
        "version_document": "pass",
        "installer_key": "fail",
        "cleanup": "pass",
    }
    assert "installer_key: FAIL smoke_install_failed" in capsys.readouterr().err
    assert not root.exists()


def test_an_unexpected_error_is_a_red_step_that_names_only_its_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root, boom="candidate"), steps) as ok:
        assert ok is False
    err = capsys.readouterr().err
    assert steps == {"candidate": "fail", "cleanup": "pass"}
    assert "candidate: FAIL smoke_step_error (KeyError)" in err
    assert "secret-looking text" not in err
    assert not root.exists()


def test_a_body_that_raises_still_removes_the_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(RuntimeError):
        with vi.verified_install(_Fake(root), {}):
            raise RuntimeError("later step")
    assert not root.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_a_read_only_directory_inside_the_root_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    locked = root / "secrets"
    locked.mkdir(parents=True)
    (locked / "mask-secret").write_text("s")
    locked.chmod(0o500)
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root), steps):
        pass
    assert not root.exists()
    assert steps["cleanup"] == "pass"


def test_a_root_that_cannot_be_removed_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(shutil, "rmtree", lambda *args, **kwargs: None)
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root), steps):
        pass
    assert steps["cleanup"] == "fail"
    assert "cleanup: FAIL smoke_temp_root_left" in capsys.readouterr().err


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_an_unreadable_directory_inside_the_root_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    locked = root / "secrets"
    locked.mkdir(parents=True)
    (locked / "mask-secret").write_text("s")
    locked.chmod(0o000)
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root), steps):
        pass
    assert not root.exists()
    assert steps["cleanup"] == "pass"


def test_a_handler_given_os_open_does_not_break_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "f").write_text("x")

    raised: list[Exception] = []

    def fake_rmtree(path: Path, onerror=None, **kwargs: object) -> None:
        try:
            onerror(os.open, str(path), (OSError, OSError("denied"), None))
        except Exception as exc:  # the handler must not raise, whatever it is handed
            raised.append(exc)

    monkeypatch.setattr(shutil, "rmtree", fake_rmtree)
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root), steps):
        pass
    assert raised == []
    assert steps["cleanup"] == "fail"


def test_an_unexpected_error_while_removing_still_sets_the_cleanup_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(shutil, "rmtree", boom)
    steps: dict[str, str] = {}
    with vi.verified_install(_Fake(root), steps):
        pass
    assert steps["cleanup"] == "fail"
