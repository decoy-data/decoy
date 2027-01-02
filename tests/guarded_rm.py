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
LIMIT = {limit!r}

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
    full = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    full = full.rstrip("/") or "/"
    leaf = os.path.basename(full)
    # Resolve the folder part with its links first, so "link/../x" means what the system means.
    parent = os.path.realpath(os.path.dirname(full))
    target = os.path.join(parent, leaf)
    if leaf in ("", ".", "..") or not target.startswith(ROOT + os.sep):
        denied.append(target)
calls = open(LOG, encoding="utf-8").read().count("\\n")
limit = None
if os.path.exists(LIMIT):
    limit = int(open(LIMIT, encoding="utf-8").read())
stop = limit is not None and calls >= limit
tag = "DENIED " if denied else "STOPPED " if stop else ""
with open(LOG, "a", encoding="utf-8") as log:
    log.write(tag + NAME + " " + " ".join(args) + "\\n")
if denied:
    sys.stderr.write("guarded " + NAME + ": outside the test folder: " + " ".join(denied) + "\\n")
    sys.exit(1)
if stop:
    sys.stderr.write("guarded " + NAME + ": stopped here, as if the run had been killed\\n")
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
                    limit=str(folder / "stop_after"),
                )
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def path(self, rest: str | None = None) -> str:
        return os.pathsep.join([str(self.folder), os.environ["PATH"] if rest is None else rest])

    def stop_after(self, calls: int | None) -> None:
        """Every call after the first `calls` fails, so a run ends there as if it were killed."""
        limit = self.folder / "stop_after"
        if calls is None:
            limit.unlink(missing_ok=True)
        else:
            limit.write_text(str(calls))

    def calls(self) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line]

    def denied(self) -> list[str]:
        return [line for line in self.calls() if line.startswith("DENIED")]

    def done(self) -> list[str]:
        """The calls that reached the real tool."""
        return [line for line in self.calls() if line.startswith(("rm ", "rmdir "))]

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
