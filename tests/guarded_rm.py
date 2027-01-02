"""A test-only `rm` and `rmdir` that cannot delete outside one folder.

An uninstall test puts these two scripts first on PATH. Each writes its arguments to a log, then
acts only when every path it was given lies strictly inside the test's folder, with the parent
folder's links resolved; otherwise it logs the call as DENIED and exits 1. Whatever the script
under test does wrong, a deletion cannot leave the folder.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

_SCRIPT = """#!{python}
import os, sys

ROOT = {root!r}
LOG = {log!r}
REAL = {real!r}
NAME = {name!r}

args = sys.argv[1:]
paths = []
options_over = False
for arg in args:
    if options_over or not arg.startswith("-"):
        paths.append(arg)
    elif arg == "--":
        options_over = True
denied = []
for path in paths:
    parent = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    target = os.path.join(parent, os.path.basename(path.rstrip("/")) or "/")
    if not target.startswith(ROOT + os.sep):
        denied.append(target)
with open(LOG, "a", encoding="utf-8") as log:
    log.write(("DENIED " if denied else "") + NAME + " " + " ".join(args) + "\\n")
if denied:
    sys.stderr.write("guarded " + NAME + ": outside the test folder: " + " ".join(denied) + "\\n")
    sys.exit(1)
os.execv(REAL, [REAL] + args)
"""


class GuardedRm:
    """The two scripts, the PATH that puts them first, and the log of every call."""

    def __init__(self, folder: Path, root: Path) -> None:
        self.root = root.resolve()
        self.folder = folder
        self.log = folder / "calls.log"
        folder.mkdir(parents=True, exist_ok=True)
        self.log.write_text("")
        for name in ("rm", "rmdir"):
            real = shutil.which(name)
            assert real, f"no real {name} to hand the allowed calls to"
            script = folder / name
            script.write_text(
                _SCRIPT.format(
                    python=sys.executable,
                    root=str(self.root),
                    log=str(self.log),
                    real=real,
                    name=name,
                )
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def path(self, rest: str | None = None) -> str:
        return os.pathsep.join([str(self.folder), os.environ["PATH"] if rest is None else rest])

    def calls(self) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line]

    def denied(self) -> list[str]:
        return [line for line in self.calls() if line.startswith("DENIED")]

    def assert_first_on_path(self, env: dict[str, str]) -> None:
        """The shell that runs the script under test resolves rm and rmdir to these two."""
        found = subprocess.run(
            ["sh", "-c", "command -v rm; command -v rmdir"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        assert found == [str(self.folder / "rm"), str(self.folder / "rmdir")], found
