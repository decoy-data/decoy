"""The program is called `decoy` however it is started, so help and completion name it.

The bundle launcher runs `python -I -B -m decoy`; a pip install runs the `decoy` script. Both
shapes are started here as real processes.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

# Typer finds the shell from the parent process. This switch of Typer (not of Decoy) makes the
# two completion options take the shell as a value, so the test does not depend on the parent.
NAME_THE_SHELL = {"_TYPER_COMPLETE_TEST_DISABLE_SHELL_DETECTION": "1"}


@pytest.fixture
def launcher(tmp_path: Path) -> Path:
    """A file named `decoy` that starts the program the way the bundle launcher does."""
    path = tmp_path / "bin" / "decoy"
    path.parent.mkdir()
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -B -m decoy "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _run(cmd: list[str], **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        env={**os.environ, "COLUMNS": "200", **env},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )


def test_help_names_the_program_decoy(launcher: Path) -> None:
    done = _run([str(launcher), "--help"])
    assert done.returncode == 0, done.stderr
    assert "Usage: decoy" in done.stdout
    assert "python" not in done.stdout.split("Options")[0]


@pytest.mark.parametrize(
    ("shell", "must_have"),
    [
        ("bash", "complete -o default -F _decoy_completion decoy"),
        ("zsh", "compdef _decoy_completion decoy"),
        ("fish", "complete --command decoy "),
    ],
)
def test_show_completion_registers_decoy(launcher: Path, shell: str, must_have: str) -> None:
    done = _run([str(launcher), "--show-completion", shell], **NAME_THE_SHELL)
    assert done.returncode == 0, done.stderr
    assert must_have in done.stdout
    assert "python" not in done.stdout.lower()
    assert "_DECOY_COMPLETE" in done.stdout


def test_install_completion_writes_files_named_decoy(launcher: Path, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    done = _run(
        [str(launcher), "--install-completion", "bash"],
        HOME=str(home),
        XDG_CONFIG_HOME=str(home),
        **NAME_THE_SHELL,
    )
    assert done.returncode == 0, done.stderr
    written = sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file())
    assert ".bash_completions/decoy.sh" in written
    assert not [name for name in written if " " in name]


def test_bash_completion_completes_a_command_name(launcher: Path) -> None:
    done = _run(
        [str(launcher)],
        _DECOY_COMPLETE="complete_bash",
        COMP_WORDS="decoy ru",
        COMP_CWORD="1",
    )
    assert done.returncode == 0, done.stderr
    assert any(line.split(",")[-1] == "run" for line in done.stdout.splitlines())
