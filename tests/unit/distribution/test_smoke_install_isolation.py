"""The build smoke writes only inside a run folder it makes itself.

It builds decoy-cli wheels that pin its own ephemeral key. That must never reach the checkout's
shipped pin pair, the caller's --wheels directory is only read, and --work is only a parent
folder: the harness never deletes it or writes into it. A failed first bundle build is the case
that used to leave things behind.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from packaging_tools import smoke_install as smoke

PIN_NAMES = ("release_key.pub.pem", "release_key.allowed_signers")


class _Calls:
    """Every subprocess call the smoke makes, with the `uv build` and bundle build faked."""

    def __init__(self) -> None:
        self.runs: list[tuple[list[str], dict]] = []
        self.pins_at_build: list[list[bytes]] = []


@pytest.fixture
def calls(monkeypatch) -> _Calls:
    seen = _Calls()
    real_run = subprocess.run
    pins = [smoke.REPO_ROOT / "src" / "decoy" / "distribution" / name for name in PIN_NAMES]

    def fake_run(argv, *args, **kwargs):
        seen.runs.append((list(argv), kwargs))
        if argv[0] == "uv":  # the wheel build: record the checkout pins, write a stand-in wheel
            seen.pins_at_build.append([path.read_bytes() for path in pins])
            out = Path(argv[argv.index("-o") + 1])
            (out / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"a smoke wheel")
            return subprocess.CompletedProcess(argv, 0)
        if "packaging_tools.build_bundle" in argv:
            raise subprocess.CalledProcessError(1, argv)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(smoke.subprocess, "run", fake_run)
    return seen


def _caller_wheels(path: Path) -> dict[str, bytes]:
    path.mkdir(exist_ok=True)
    (path / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"the caller's cli wheel")
    (path / "decoy_engine-1.0-py3-none-any.whl").write_bytes(b"an engine wheel")
    return {item.name: item.read_bytes() for item in path.iterdir()}


def _smoke(python: Path | str, wheels: Path | str, work: Path | str | None) -> None:
    argv = ["--python", str(python), "--wheels", str(wheels)]
    with pytest.raises(subprocess.CalledProcessError):
        smoke.main(argv + (["--work", str(work)] if work is not None else []))


def test_a_failed_first_bundle_build_leaves_the_checkout_and_the_callers_wheels_alone(
    tmp_path, calls
):
    pins = [smoke.REPO_ROOT / "src" / "decoy" / "distribution" / name for name in PIN_NAMES]
    pins_before = [path.read_bytes() for path in pins]
    wheels = tmp_path / "caller_wheels"
    wheels_before = _caller_wheels(wheels)

    _smoke(tmp_path / "py", wheels, tmp_path / "w")

    assert calls.pins_at_build == [pins_before]  # never edited, even while the wheel is built
    assert [path.read_bytes() for path in pins] == pins_before
    assert {item.name: item.read_bytes() for item in wheels.iterdir()} == wheels_before


def test_work_is_only_a_parent_and_may_be_the_callers_wheel_directory(tmp_path, calls):
    wheels = tmp_path / "wheels"
    before = _caller_wheels(wheels)
    (wheels / "sentinel.txt").write_text("keep me")
    before["sentinel.txt"] = b"keep me"

    _smoke(tmp_path / "py", wheels, wheels)  # --work is the same folder as --wheels

    assert {item.name: item.read_bytes() for item in wheels.iterdir() if item.is_file()} == before
    assert not list(wheels.glob("release-key*"))  # no key at its top level
    assert len(list(wheels.glob("decoy-smoke-*"))) == 1  # the run folder is inside it


def test_relative_paths_become_absolute_before_any_child_process_sees_them(
    tmp_path, calls, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    _caller_wheels(tmp_path / "wheels")

    _smoke("py", "wheels", "parent")

    assert calls.runs
    for argv, kwargs in calls.runs:
        if argv[0] == "uv":
            assert Path(argv[argv.index("-o") + 1]).is_absolute()
        if "packaging_tools.build_bundle" in argv:
            for flag in ("--python", "--wheels", "--out"):
                assert Path(argv[argv.index(flag) + 1]).is_absolute(), flag
        if kwargs.get("cwd") is not None:
            assert Path(kwargs["cwd"]).is_absolute()
        env_path = kwargs.get("env", {}).get("PYTHONPATH", "")
        assert all(Path(part).is_absolute() for part in env_path.split(os.pathsep) if part)


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_the_source_copy_holds_tracked_and_unignored_files_only(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init", "-q")
    (repo / ".gitignore").write_text("data/\n*.key\n")
    (repo / "tracked.txt").write_text("tracked")
    (repo / "data").mkdir()
    (repo / "data" / "big.bin").write_bytes(b"ignored dataset")
    (repo / "secret.key").write_text("ignored key")
    git("add", ".gitignore", "tracked.txt")
    (repo / "untracked.txt").write_text("new, not ignored")
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)

    copy = smoke._stage_source(tmp_path / "run")

    assert (copy / "tracked.txt").read_text() == "tracked"
    assert (copy / "untracked.txt").read_text() == "new, not ignored"
    assert not (copy / "data").exists() and not (copy / "secret.key").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_a_read_only_wheel_directory_is_copied_without_being_written(tmp_path, calls):
    wheels = tmp_path / "wheels"
    before = _caller_wheels(wheels)
    wheels.chmod(0o555)
    try:
        _smoke(
            tmp_path / "py", wheels, tmp_path / "w"
        )  # fails at the fake bundle build, not on copy
    finally:
        wheels.chmod(0o755)
    assert {item.name: item.read_bytes() for item in wheels.iterdir()} == before


def test_the_run_folder_is_owner_only(tmp_path, calls):
    wheels = tmp_path / "wheels"
    _caller_wheels(wheels)

    _smoke(tmp_path / "py", wheels, tmp_path / "parent")

    (run_folder,) = (tmp_path / "parent").glob("decoy-smoke-*")
    assert stat.S_IMODE(run_folder.stat().st_mode) == 0o700


def test_the_smoke_never_uses_a_tree_copy():
    """One copy path, file by file: a tree copy follows ignored data and caller folders."""
    text = Path(smoke.__file__).read_text(encoding="utf-8")
    assert "copytree" + "(" not in text
