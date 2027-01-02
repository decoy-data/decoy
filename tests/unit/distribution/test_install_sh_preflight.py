"""install.sh looks at the machine before it lays anything down: tools, HOME, launcher folder.

Each case stops before any download, any extraction and any temp folder, so none of them
deletes a file. They run inside `tmp_path` with HOME and the Decoy folders pointing into it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.guarded_rm import GuardedRm
from tests.unit.distribution._helpers import INSTALL_SH, profile_isolation

SH = shutil.which("sh") or "/bin/sh"
TOOLS = (
    "uname",
    "tar",
    "mktemp",
    "mkdir",
    "find",
    "head",
    "cut",
    "tr",
    "date",
    "grep",
    "sed",
    "cat",
    "dirname",
)


def _run(env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SH, str(INSTALL_SH)],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )


def _env(tmp_path: Path, path: str) -> dict[str, str]:
    env = {"PATH": path, **profile_isolation(tmp_path)}
    env["DECOY_HOME"] = str(tmp_path / "dh")
    env["DECOY_BIN_DIR"] = str(tmp_path / "bin")
    return env


def _tools_without(tmp_path: Path, *missing: str) -> str:
    tools = tmp_path / "tools"
    GuardedRm(tools, tmp_path)  # the only rm and rmdir on this PATH act inside tmp_path
    for name in TOOLS:
        found = shutil.which(name)
        if found and name not in missing:
            (tools / name).symlink_to(found)
    return str(tools)


def test_no_checksum_tool_is_named_before_any_comparison(tmp_path: Path) -> None:
    path = _tools_without(tmp_path, "sha256sum", "shasum")
    assert (
        shutil.which("sha256sum", path=path) is None and shutil.which("shasum", path=path) is None
    )
    done = _run(_env(tmp_path, path), tmp_path)
    assert done.returncode == 1
    assert "required tool not found: sha256sum or shasum" in done.stderr
    assert "MISMATCH" not in done.stderr
    assert not (tmp_path / "dh").exists()


def test_a_missing_home_gets_a_clear_message(tmp_path: Path) -> None:
    env = {"PATH": _tools_without(tmp_path)}
    done = _run(env, tmp_path)
    assert done.returncode == 1
    assert "HOME is not set" in done.stderr
    assert "parameter not set" not in done.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only folder")
@pytest.mark.parametrize("shape", ["read_only_folder", "read_only_parent", "launcher_is_a_folder"])
def test_an_unwritable_launcher_folder_is_found_before_anything_is_laid_down(
    tmp_path: Path, shape: str
) -> None:
    env = _env(tmp_path, GuardedRm(tmp_path / "guard", tmp_path).path())
    bin_dir = Path(env["DECOY_BIN_DIR"])
    if shape == "read_only_folder":
        bin_dir.mkdir()
        bin_dir.chmod(0o555)
    elif shape == "read_only_parent":
        (tmp_path / "ro").mkdir()
        (tmp_path / "ro").chmod(0o555)
        env["DECOY_BIN_DIR"] = str(tmp_path / "ro" / "deeper" / "bin")
    else:
        (bin_dir / "decoy").mkdir(parents=True)
    # An offline install that would otherwise fail on the missing bundle: the launcher check
    # has to come first.
    env["DECOY_LOCAL_BUNDLE"] = str(tmp_path / "missing.tar.gz")
    try:
        done = _run(env, tmp_path)
    finally:
        for folder in (bin_dir, tmp_path / "ro"):
            if folder.exists():
                folder.chmod(0o755)
    assert done.returncode == 1
    assert "launcher" in done.stderr and "Nothing was installed" in done.stderr
    assert "offline install needs" not in done.stderr
    assert "Traceback" not in done.stderr
    assert not (tmp_path / "dh").exists()


@pytest.mark.parametrize("name", ["DECOY_HOME", "DECOY_BIN_DIR"])
def test_a_variable_that_is_set_but_empty_is_refused(tmp_path: Path, name: str) -> None:
    env = _env(tmp_path, _tools_without(tmp_path))
    env[name] = ""
    done = _run(env, tmp_path)
    assert done.returncode == 1 and f"{name} is set but empty" in done.stderr
