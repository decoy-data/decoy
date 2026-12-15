"""The build smoke writes only inside a run folder it makes itself.

It builds decoy-cli wheels that pin its own ephemeral key. That must never reach the checkout's
shipped pin pair and the caller's --wheels directory are only read. The run folder is always
made under the system temp dir, which must not sit inside any of them. The source copy is the
staged index only, read from git's object store. A failed first bundle build is the case that
used to leave things behind.
"""

from __future__ import annotations

import builtins
import hashlib
import io
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import smoke_install as smoke
from tests.conftest import public_pem

PIN_NAMES = ("release_key.pub.pem", "release_key.allowed_signers")
REAL_ROOT = Path(__file__).resolve().parents[3]
REAL_PINS = [REAL_ROOT / "src" / "decoy" / "distribution" / name for name in PIN_NAMES]
# Hashed at import (collection), before any test runs; compared by the last test in this file.
REAL_PIN_HASHES = [hashlib.sha256(path.read_bytes()).hexdigest() for path in REAL_PINS]


def _raw_read(path: Path) -> bytes:
    """Read bytes below the patched `open` hooks, so the test's own reads are not recorded."""
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks = []
        while chunk := os.read(fd, 1 << 16):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


class _Calls:
    """Every subprocess call the smoke makes, with the `uv build` and bundle build faked, and the
    disposable checkout the smoke sees as its "live" one."""

    def __init__(self, live: Path) -> None:
        self.live = live
        self.pins = [live / "src" / "decoy" / "distribution" / name for name in PIN_NAMES]
        self.runs: list[tuple[list[str], dict]] = []
        self.pins_at_build: list[list[bytes]] = []


@pytest.fixture
def calls(tmp_path_factory, monkeypatch):
    """Run the smoke against a disposable checkout, never the real one.

    A tmp git repo holds the pin pair; `smoke.REPO_ROOT` and `sign_release`'s checkout root and
    pair directory point at it. No test reads or writes the real pin files, so there is nothing
    to restore."""
    from packaging_tools import sign_release

    live = tmp_path_factory.mktemp("live_checkout")
    dist = live / "src" / "decoy" / "distribution"
    dist.mkdir(parents=True)
    (live / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n')
    (live / "src" / "decoy" / "_version.py").write_text('__version__ = "0.1.0"\n')
    (dist / PIN_NAMES[0]).write_text(
        "-----BEGIN PUBLIC KEY-----\nlive pin\n-----END PUBLIC KEY-----\n"
    )
    (dist / PIN_NAMES[1]).write_text("live signer\n")
    for git_args in (["init", "-q"], ["add", "."]):
        subprocess.run(["git", "-C", str(live), *git_args], check=True, capture_output=True)
    monkeypatch.setattr(smoke, "REPO_ROOT", live)
    monkeypatch.setattr(sign_release, "_CHECKOUT_ROOT", live)
    monkeypatch.setattr(sign_release, "_PAIR_DIR", dist)

    seen = _Calls(live)
    real_run = subprocess.run

    def fake_run(argv, *args, **kwargs):
        seen.runs.append((list(argv), kwargs))
        if argv[0] == "uv":  # the wheel build: record the live pins, write a stand-in wheel
            seen.pins_at_build.append([_raw_read(path) for path in seen.pins])
            out = Path(argv[argv.index("-o") + 1])
            (out / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"a smoke wheel")
            return subprocess.CompletedProcess(argv, 0)
        if argv[1:2] == ["-c"] and "pair_paths" in argv[2]:
            # A child that resolves its pin pair in the LIVE checkout (as it did on CI, where the
            # editable install won the import). The smoke must not depend on such a probe.
            return subprocess.CompletedProcess(argv, 0, "\n".join(map(str, seen.pins)) + "\n", "")
        if "packaging_tools.smoke_stage" in argv:
            raise subprocess.CalledProcessError(1, argv)
        if "packaging_tools.make_version_document" in argv:
            return subprocess.CompletedProcess(argv, 0)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(smoke.subprocess, "run", fake_run)
    return seen


def _caller_wheels(path: Path) -> dict[str, bytes]:
    path.mkdir(exist_ok=True)
    (path / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"the caller's cli wheel")
    (path / "decoy_engine-1.0-py3-none-any.whl").write_bytes(b"an engine wheel")
    return {item.name: item.read_bytes() for item in path.iterdir()}


def _smoke(python: Path | str, wheels: Path | str, temp: Path | str, monkeypatch) -> None:
    """Run the smoke with the system temp dir set to ``temp``; the first bundle build fails."""
    Path(temp).mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    with pytest.raises(subprocess.CalledProcessError):
        smoke.main(["--python-archive", str(python), "--wheels", str(wheels)])


def test_a_failed_first_bundle_build_leaves_the_checkout_and_the_callers_wheels_alone(
    tmp_path, calls, monkeypatch
):
    pins = calls.pins
    pins_before = [path.read_bytes() for path in pins]
    wheels = tmp_path / "caller_wheels"
    wheels_before = _caller_wheels(wheels)

    _smoke(tmp_path / "py", wheels, tmp_path / "w", monkeypatch)

    assert calls.pins_at_build == [pins_before]  # never edited, even while the wheel is built
    assert [path.read_bytes() for path in pins] == pins_before
    assert {item.name: item.read_bytes() for item in wheels.iterdir()} == wheels_before


def test_work_flag_is_gone_and_a_temp_dir_inside_the_checkout_or_wheels_is_refused(
    tmp_path, calls, monkeypatch
):
    wheels = tmp_path / "wheels"
    before = _caller_wheels(wheels)

    with pytest.raises(SystemExit):  # argparse: unrecognized argument
        smoke.main(["--python-archive", "py", "--wheels", str(wheels), "--work", str(tmp_path)])
    for inside in (smoke.REPO_ROOT / "tmp-smoke-probe", wheels / "tmp", tmp_path / "py" / "tmp"):
        monkeypatch.setattr(tempfile, "tempdir", str(inside))
        with pytest.raises(SystemExit, match="TMPDIR"):
            smoke.main(["--python-archive", str(tmp_path / "py"), "--wheels", str(wheels)])
    assert not (smoke.REPO_ROOT / "tmp-smoke-probe").exists()
    assert not list(wheels.glob("decoy-smoke-*"))
    assert {item.name: item.read_bytes() for item in wheels.iterdir()} == before
    assert not calls.runs  # refused before anything ran


def test_relative_paths_become_absolute_before_any_child_process_sees_them(
    tmp_path, calls, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    _caller_wheels(tmp_path / "wheels")

    _smoke("py", "wheels", "parent", monkeypatch)

    assert calls.runs
    for argv, kwargs in calls.runs:
        if argv[0] == "uv":
            assert Path(argv[argv.index("-o") + 1]).is_absolute()
        if "packaging_tools.smoke_stage" in argv:
            for flag in ("--python-archive", "--wheels", "--out"):
                assert Path(argv[argv.index(flag) + 1]).is_absolute(), flag
        if kwargs.get("cwd") is not None:
            assert Path(kwargs["cwd"]).is_absolute()
        env_path = kwargs.get("env", {}).get("PYTHONPATH", "")
        assert all(Path(part).is_absolute() for part in env_path.split(os.pathsep) if part)


def _git_repo(path: Path):
    path.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

    git("init", "-q")
    return git


needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")


@needs_git
def test_the_source_copy_holds_indexed_files_only(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    git = _git_repo(repo)
    (repo / ".gitignore").write_text("data/\n*.key\n")
    (repo / "src" / "decoy").mkdir(parents=True)
    (repo / "src" / "decoy" / "tracked.py").write_text("tracked")
    (repo / "data").mkdir()
    (repo / "data" / "big.bin").write_bytes(b"ignored dataset")
    git("add", ".gitignore", "src")
    (repo / "src" / "decoy" / "generated.key").write_text("untracked, not ignored by name")
    (repo / "src" / "decoy" / "scratch.txt").write_text("untracked and not ignored")
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)

    copy = smoke._stage_source(tmp_path / "run")

    assert (copy / "src" / "decoy" / "tracked.py").read_text() == "tracked"
    assert sorted(path.name for path in (copy / "src" / "decoy").iterdir()) == ["tracked.py"]
    assert not (copy / "data").exists()


@needs_git
def test_a_symlinked_parent_directory_does_not_reach_the_source_copy(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    git = _git_repo(repo)
    (repo / "templates").mkdir()
    (repo / "templates" / "a.txt").write_text("indexed")
    git("add", "templates")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("outside bytes")
    (outside / "extra.txt").write_text("not in the index")
    shutil.rmtree(repo / "templates")
    (repo / "templates").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)

    copy = smoke._stage_source(tmp_path / "run")

    assert (copy / "templates" / "a.txt").read_text() == "indexed"
    assert not (copy / "templates" / "extra.txt").exists()


@needs_git
def test_staged_changes_are_built_and_unstaged_ones_are_not(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    git = _git_repo(repo)
    (repo / "staged.txt").write_text("v1")
    (repo / "unstaged.txt").write_text("v1")
    git("add", ".")
    (repo / "staged.txt").write_text("v2 staged")
    git("add", "staged.txt")
    (repo / "unstaged.txt").write_text("v2 not staged")
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)

    copy = smoke._stage_source(tmp_path / "run")

    assert (copy / "staged.txt").read_text() == "v2 staged"
    assert (copy / "unstaged.txt").read_text() == "v1"


@needs_git
def test_a_tracked_symlink_entry_is_refused(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    git = _git_repo(repo)
    (repo / "real.txt").write_text("real")
    (repo / "link.txt").symlink_to("real.txt")
    git("add", "real.txt", "link.txt")
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)

    with pytest.raises(SystemExit, match="symlink"):
        smoke._stage_source(tmp_path / "run")
    assert not (tmp_path / "run").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_a_read_only_wheel_directory_is_copied_without_being_written(tmp_path, calls, monkeypatch):
    wheels = tmp_path / "wheels"
    before = _caller_wheels(wheels)
    wheels.chmod(0o555)
    try:
        _smoke(tmp_path / "py", wheels, tmp_path / "w", monkeypatch)  # fails at the fake build
    finally:
        wheels.chmod(0o755)
    assert {item.name: item.read_bytes() for item in wheels.iterdir()} == before


def test_the_run_folder_is_owner_only(tmp_path, calls, monkeypatch):
    wheels = tmp_path / "wheels"
    _caller_wheels(wheels)

    _smoke(tmp_path / "py", wheels, tmp_path / "parent", monkeypatch)

    (run_folder,) = (tmp_path / "parent").glob("decoy-smoke-*")
    assert stat.S_IMODE(run_folder.stat().st_mode) == 0o700


def _inside(path: object, root: Path) -> bool:
    try:
        return Path(os.fspath(path)).resolve().is_relative_to(root)  # type: ignore[arg-type]
    except (TypeError, ValueError, OSError):
        return False


def test_no_build_step_touches_the_live_checkout_after_the_export(tmp_path, calls, monkeypatch):
    """Only the two git commands may point at REPO_ROOT. Everything else runs from the staged copy."""
    live = smoke.REPO_ROOT.resolve()
    opened: list[str] = []
    real_open = builtins.open

    def recording_open(file, *args, **kwargs):
        if _inside(file, live):
            opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    wheels = tmp_path / "wheels"
    _caller_wheels(wheels)
    monkeypatch.setattr(builtins, "open", recording_open)
    monkeypatch.setattr(io, "open", recording_open)
    # Python 3.10's pathlib binds io.open at import, so patch Path.open too (read_*/write_* use it).
    real_path_open = Path.open

    def recording_path_open(self, *args, **kwargs):
        if _inside(self, live):
            opened.append(os.fspath(self))
        return real_path_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", recording_path_open)
    _smoke(tmp_path / "py", wheels, tmp_path / "t", monkeypatch)
    # The later steps need a running bundle, so the version document call is made directly.
    source = tmp_path / "t" / "elsewhere"
    source.mkdir()
    smoke._make_version_doc(
        tmp_path, tmp_path / "v.json", "http://x", "0.1.0", tmp_path / "k", source
    )
    monkeypatch.undo()

    assert not opened, opened
    for argv, kwargs in calls.runs:
        if argv[0] == "git":
            continue
        values = [str(arg) for arg in argv[1:]] + [str(kwargs.get("cwd", ""))]
        values += kwargs.get("env", {}).get("PYTHONPATH", "").split(os.pathsep)
        inside = [v for v in values if Path(v).is_absolute() and _inside(v, live)]
        assert not inside, (argv[:3], values)


@needs_git
def test_a_working_tree_notice_that_differs_from_the_index_does_not_reach_the_bundle(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    git = _git_repo(repo)
    (repo / "packaging_tools").mkdir()
    (repo / "packaging_tools" / "__init__.py").write_text("")
    (repo / "packaging_tools" / "smoke_stage.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.mkdir(parents=True)\n"
        "root = Path(__file__).resolve().parents[1]\n"
        "(out / 'NOTICE').write_bytes((root / 'NOTICE').read_bytes())\n"
    )
    (repo / "NOTICE").write_text("indexed notice")
    git("add", ".")
    (repo / "NOTICE").write_text("edited in the working tree")
    monkeypatch.setattr(smoke, "REPO_ROOT", repo)
    source = smoke._stage_source(tmp_path / "run")

    smoke._run_build_bundle(
        tmp_path / "py", tmp_path / "wheels", tmp_path / "out", "0.1.0", tmp_path / "k", source
    )

    assert (tmp_path / "out" / "NOTICE").read_text() == "indexed notice"


def test_the_live_checkout_is_named_only_where_the_allowlist_says():
    """REPO_ROOT may appear in its definition, the two git commands, the temp-dir guard and the
    candidate-mode pipeline path. Any new use in the build path fails here."""
    allowed = (
        "REPO_ROOT = ",
        '"-C", str(REPO_ROOT)',
        "(REPO_ROOT, python_archive, caller_wheels)",
        "NATIVE_PIPELINE = REPO_ROOT",
    )
    lines = Path(smoke.__file__).read_text(encoding="utf-8").splitlines()
    stray = [
        line.strip()
        for line in lines
        if "REPO_ROOT" in line and not any(a in line for a in allowed)
    ]
    assert stray == []


def test_the_smoke_never_uses_a_tree_copy():
    """One copy path, file by file: a tree copy follows ignored data and caller folders."""
    text = Path(smoke.__file__).read_text(encoding="utf-8")
    assert "copytree" + "(" not in text


def test_the_pin_pair_is_written_only_inside_the_staged_source(tmp_path, calls):
    pins = calls.pins
    before = [path.read_bytes() for path in pins]
    source = tmp_path / "source"
    (source / "src" / "decoy" / "distribution").mkdir(parents=True)
    (source / "pyproject.toml").write_text('[project]\nversion = "0.0.0"\n')
    (source / "src" / "decoy" / "_version.py").write_text('__version__ = "0.0.0"\n')
    pub = tmp_path / "pub.pem"
    pub.write_text(public_pem(Ed25519PrivateKey.generate()))
    wheels = tmp_path / "wheels"
    wheels.mkdir()

    smoke._build_cli_wheel("0.1.0", wheels, source, pub)

    assert [path.read_bytes() for path in pins] == before
    assert (source / "src" / "decoy" / "distribution" / PIN_NAMES[0]).read_text() == pub.read_text()


def test_the_fixtures_live_checkout_is_not_the_real_one(calls):
    from packaging_tools import sign_release

    assert smoke.REPO_ROOT.resolve() != REAL_ROOT
    assert not smoke.REPO_ROOT.resolve().is_relative_to(REAL_ROOT)
    assert sign_release._CHECKOUT_ROOT.resolve() == smoke.REPO_ROOT.resolve()


def test_zz_the_real_pin_files_are_byte_identical_after_this_file_ran():
    now = [hashlib.sha256(path.read_bytes()).hexdigest() for path in REAL_PINS]
    assert now == REAL_PIN_HASHES
