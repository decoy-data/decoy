"""The QA tester sandbox: the argv table, the Linux and Tart lifecycles and their helpers
(QA-BETA plan 10a).

This package holds what every lifecycle shares: the fixed-message error, the result of one command
and the real command runner. Tests pass a fake runner, so no container or guest starts in a unit
test. Nothing outside `argv.py` builds a `podman`, `tart`, `ssh` or `squid` command.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scripts.qa.session_record import SessionRecordError

TIMED_OUT = 124  # the exit code `timeout(1)` uses, so a caller sees one value for "ran too long"


# A sandbox step refused or failed. The message is fixed and never holds a value. The saved
# session file is shared data (`scripts/qa/session_record.py`), so its refusals are the same class.
SandboxError = SessionRecordError


@dataclass(frozen=True)
class Result:
    code: int
    out: bytes = b""


# run(argv, timeout=None, stdin=None, stdout_fd=None) -> Result. `stdin` is bytes for the child;
# `stdout_fd` sends stdout and stderr to an open descriptor (the node-local capture).
Run = Callable[..., Result]


def run_command(
    argv: list[str],
    *,
    timeout: float | None = None,
    stdin: bytes | None = None,
    stdout_fd: int | None = None,
) -> Result:
    """Run one command with no shell and a closed stdin unless bytes are given."""
    sink = stdout_fd if stdout_fd is not None else subprocess.PIPE
    try:
        done = subprocess.run(
            argv,
            input=stdin if stdin is not None else None,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            stdout=sink,
            stderr=subprocess.STDOUT if stdout_fd is not None else subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            cwd="/",
        )
    except subprocess.TimeoutExpired:
        return Result(TIMED_OUT)
    except OSError:
        return Result(127)  # the program is not installed: a failure, never a traceback with paths
    return Result(done.returncode, done.stdout or b"")


QA_DIR = Path(__file__).resolve().parents[1]


def check_module_copies(out: bytes, names: tuple[str, ...] = ("io.py", "submission.py")) -> None:
    """AT-17: the `sha256sum` output for a sandbox's copies must match the repository files.

    One line per module, `<hex>  <path>`. A missing line, an extra line or a differing hash
    refuses the pass, so a stale image or base VM never runs a tester.
    """
    seen = {}
    for line in out.decode("utf-8", "replace").splitlines():
        digest, _, path = line.partition("  ")
        seen[path.rsplit("/", 1)[-1]] = digest.strip()
    for name in names:
        want = hashlib.sha256((QA_DIR / name).read_bytes()).hexdigest()
        if seen.get(name) != want:
            raise SandboxError("a module copy in the sandbox differs from the repository file")
    if set(seen) != set(names):
        raise SandboxError("a module copy in the sandbox differs from the repository file")
