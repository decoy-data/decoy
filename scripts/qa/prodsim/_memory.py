"""One run under a memory limit: the systemd scope that holds it, and the notice it must print.

The CLI promises that a linked job which `auto` routes to `sequential` says, before it starts, what
the host allows: one stderr line with a lower bound, a budget and the host limit. A limit that only
this run is under shows that the figure is the run's own limit and not the memory of the node.

The scope also turns swap off for the run. With swap, a limit that is too tight can make the job slow
and the node busy without a kill, so nobody learns that the limit was wrong.
"""

from __future__ import annotations

import os
import re
import resource
import secrets
import signal
import subprocess
from collections.abc import Sequence
from pathlib import Path

from scripts.bench.supervise import Supervised

NOTICE_PREFIX = "Memory fit not proven:"
TOO_TIGHT = "setup: memory limit too tight"
_READ_TIMEOUT_S = 5
# A 64-bit byte count as `str` writes it. A padded one would read as a number the sweep did not see.
_COUNT = re.compile(r"0|[1-9][0-9]{0,18}")
_KILLED = (-signal.SIGKILL, 128 + signal.SIGKILL)  # the job itself, or a shell's word for it


def bus_env() -> dict[str, str]:
    """What systemd's user tools need to find the user's manager. A cron job has no such variable."""
    return {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}


class Scope:
    """A new scope for one run. Calling it reads the limit in force, until it has been read once:
    the scope exists only while the run does."""

    def __init__(self, limit_bytes: int, cgroup_root: Path) -> None:
        self.max_bytes: int | None = None  # the scope's `memory.max`, once read
        self._unit = f"decoy-prodsim-{secrets.token_hex(8)}.scope"
        self._asked = limit_bytes
        self._root = cgroup_root

    @property
    def holds(self) -> bool:
        """Whether the limit in force is the one asked for. The kernel keeps whole pages."""
        return self.max_bytes == self._asked - self._asked % resource.getpagesize()

    def command(self, argv: Sequence[str]) -> list[str]:
        """`argv` in the scope. `systemd-run --scope` becomes the command, so its process id, its
        group and its exit are the command's own. `--collect` drops the scope after a kill too."""
        head = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={self._unit}"]
        limits = ["-p", f"MemoryMax={self._asked}", "-p", "MemorySwapMax=0"]
        return [*head, *limits, "--", *argv]

    def __call__(self) -> None:
        if self.max_bytes is None:
            self.max_bytes = self._read()

    def _read(self) -> int | None:
        show = ["systemctl", "--user", "show", "-p", "ControlGroup", "--value", self._unit]
        try:
            done = subprocess.run(
                show,
                env={**os.environ, **bus_env()},
                capture_output=True,
                text=True,
                timeout=_READ_TIMEOUT_S,
            )
            group = done.stdout.strip().lstrip("/")
            if done.returncode != 0 or not group:  # not started yet
                return None
            return int((self._root / group / "memory.max").read_text(encoding="ascii"))
        except (OSError, ValueError, subprocess.SubprocessError):  # `max` is no limit
            return None


def was_killed(process: Supervised) -> bool:
    """Whether something other than the harness's own timeout killed the run."""
    return not process.timed_out and process.returncode in _KILLED


def notice_host_limit(stderr: str) -> int | None:
    """The host limit of the one notice: its third integer. None without exactly one notice that
    holds exactly three. The words between them may change."""
    notices = [line for line in stderr.splitlines() if line.startswith(NOTICE_PREFIX)]
    if len(notices) != 1:
        return None
    # A number is taken with its sign and its separators, so `-7`, `1,024` or `.5` is not a count.
    numbers = [word.rstrip(".,") for word in re.findall(r"[-+.,]*[0-9][0-9.,]*", notices[0])]
    if len(numbers) != 3 or not all(map(_COUNT.fullmatch, numbers)):
        return None
    return int(numbers[2])
