"""One run under a memory limit: the systemd scope that holds it, and what the run says about it.

A job that holds its data and may need more memory than the host allows carries the warning
`memory_may_not_fit` in the `--json` result. The harness reads the warning by its code. It takes the
sizes from the engine's own price (`--explain-plan --json`, run in a scope of the same limit), not
from the text of the warning, which rounds them.

The scope also turns swap off for the run. With swap, a limit that is too tight can make the job slow
and the node busy without a kill, so nobody learns that the limit was wrong.
"""

from __future__ import annotations

import os
import resource
import secrets
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from scripts.bench.supervise import Supervised

TOO_TIGHT = "setup: memory limit too tight"
_READ_TIMEOUT_S = 5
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


NOTICE_CODE = "memory_may_not_fit"
# The states of the notice in a run's `--json` result.
GIVEN, ABSENT, MALFORMED = "given", "absent", "malformed"


def notice_state(envelope: object) -> str:
    """Whether the run's own result holds the memory warning: read from `result.warnings`, by its
    code and never by its wording. One entry is `given`; none is `absent`; a result whose warnings
    are not a list of objects with a code, or that names the warning twice, is `malformed`."""
    result = envelope.get("result") if isinstance(envelope, Mapping) else None
    warnings = result.get("warnings") if isinstance(result, Mapping) else None
    if not isinstance(warnings, list) or not all(
        isinstance(entry, Mapping) and isinstance(entry.get("code"), str) for entry in warnings
    ):
        return MALFORMED
    named = sum(entry["code"] == NOTICE_CODE for entry in warnings)
    return {0: ABSENT, 1: GIVEN}.get(named, MALFORMED)


def plan_memory(plan: object) -> tuple[int | None, bool | None]:
    """The limit and the notice flag of one `--explain-plan --json` document: `execution_plan.memory.
    limit_bytes` and `execution_plan.memory_notice_due`. None for a field that is not a plain one."""
    body = plan.get("execution_plan") if isinstance(plan, Mapping) else None
    body = body if isinstance(body, Mapping) else {}
    memory = body.get("memory")
    limit = memory.get("limit_bytes") if isinstance(memory, Mapping) else None
    due = body.get("memory_notice_due")
    return (
        limit if type(limit) is int else None,
        due if type(due) is bool else None,
    )


def plan_states_scope_limit(plan: object, scope_max_bytes: int | None) -> bool:
    """Whether the engine's own price, taken in a scope of the same limit, names that limit and says
    that the notice is due."""
    limit, due = plan_memory(plan)
    return scope_max_bytes is not None and limit == scope_max_bytes and due is True
