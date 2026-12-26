"""Run one `decoy` invocation under supervision (PERF-GUIDE S2a, not shipped in the wheel).

The supervisor starts the command in its own process group, times it from spawn to exit with a
monotonic clock outside the child, samples the summed RSS of the whole process tree every 100 ms,
and kills the whole group when the timeout passes. The group is also killed after a normal exit, so
no grandchild outlives an invocation. The kill goes to the group and not to the child alone, because
a masking run spawns workers that would otherwise keep running and hold memory and disk.

`classify` maps the exit to one state from the plan's exit table. `capacity_code` reads the capacity
code from a `validate` or `run` JSON envelope. Both are pure, so the tests feed them literal exits
and payloads. The guard and result states belong to the attempt code (S2c), which has the result
document; the supervisor only knows how the process ended.

No source value reaches a record from here: the captured output is capped, and the caller keeps
only the classified state, the code and the figures.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import psutil
from scripts.bench import scenarios

SAMPLE_INTERVAL_S = 0.1
MAX_OUTPUT = 1 << 20  # bytes kept of each captured stream; the JSON envelopes are far smaller
_REAP_SECONDS = 30  # how long to wait for the killed group before giving up

# Exit states of one process (plan section 5.3). `guard` and `result` come from the attempt code.
OK = "ok"
REFUSED = "refused"
TIMEOUT = "timeout"
RUNTIME = "runtime"
SIGNAL = "signal"
OTHER = "other"

EXIT_INPUT = 1  # decoy.cli.exit_codes.EXIT_INPUT: bad input, or a start the CLI refuses
EXIT_RUNTIME = 3  # decoy.cli.exit_codes.EXIT_RUNTIME, bound by the real-CLI tests
EXIT_CAPACITY = 5  # decoy.cli.exit_codes.EXIT_CAPACITY

CODE_UNAVAILABLE = "capacity refusal; code unavailable"


@dataclass(frozen=True)
class Supervised:
    """How one supervised process ended. `returncode` is negative for a signal."""

    argv: tuple[str, ...]
    returncode: int | None
    timed_out: bool
    wall_ns: int
    peak_rss_bytes: int
    missed_samples: int
    stdout: str
    stderr: str
    launch_error: str | None

    @property
    def signal(self) -> int | None:
        """The signal number that ended the process, or None for a normal exit."""
        if self.returncode is not None and self.returncode < 0:
            return -self.returncode
        return None


def default_capacity_codes() -> frozenset[str]:
    """The engine's capacity-refusal codes, through the CLI's own accessor."""
    from decoy.cli.gate import capacity_codes

    return frozenset(capacity_codes())


class _Sampler(threading.Thread):
    """Sum the RSS of a process and all its descendants until stopped; keep the highest sum."""

    def __init__(
        self, pid: int, interval_s: float, on_sample: Callable[[], None] | None = None
    ) -> None:
        super().__init__(daemon=True)
        self._on_sample = on_sample
        self._pid = pid
        self._interval = interval_s
        self._stop_event = threading.Event()
        self.peak = 0
        self.missed = 0

    def stop(self) -> None:
        self._stop_event.set()

    def _sample(self) -> int | None:
        try:
            root = psutil.Process(self._pid)
            tree = [root, *root.children(recursive=True)]
        except psutil.Error:
            return None
        total = 0
        for proc in tree:
            try:
                total += proc.memory_info().rss
            except psutil.Error:
                continue  # exited between listing and reading
        return total

    def run(self) -> None:
        while True:
            total = self._sample()
            if total is None:
                self.missed += 1
            else:
                self.peak = max(self.peak, total)
            if self._on_sample is not None:
                self._on_sample()
            if self._stop_event.wait(self._interval):
                return


def _group_alive(pgid: int) -> bool:
    """True when a process of the group still runs, or when its state cannot be read. A zombie does
    not run."""
    for pid in psutil.pids():
        try:
            if os.getpgid(pid) != pgid:
                continue
            if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                return True
        except (ProcessLookupError, psutil.NoSuchProcess):
            continue  # exited between listing and reading
        except PermissionError:
            continue  # another user's process, which is never in a group that this module started
        except psutil.AccessDenied:
            return True  # a member of the group whose state is hidden
    return False


def _kill_group(pgid: int) -> None:
    """SIGKILL every process of the group. No process of the group runs when this returns."""
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # macOS answers EPERM for a group that holds only zombies.
        if _group_alive(pgid):
            raise


def _read_capped(handle, limit: int) -> str:
    handle.seek(0)
    return handle.read(limit).decode("utf-8", "replace")


def supervise(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
    timeout_s: float = scenarios.TIMEOUT_SECONDS,
    interval_s: float = SAMPLE_INTERVAL_S,
    max_output: int = MAX_OUTPUT,
    on_sample: Callable[[], None] | None = None,
) -> Supervised:
    """Run `argv` in its own process group; time it, sample its tree and enforce the timeout.

    `env` is passed as given (the caller owns the allowlist). Output goes to temporary files so a
    chatty child cannot fill a pipe and stall. `on_sample` runs with each memory sample, in the
    sampler's thread, for a caller that watches something else about the run; it must not raise.
    """
    argv_t = tuple(str(a) for a in argv)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.monotonic_ns()
        try:
            proc = subprocess.Popen(
                argv_t,
                env=None if env is None else dict(env),
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=True,  # its own session and group: pgid == pid
            )
        except OSError as exc:
            return Supervised(argv_t, None, False, 0, 0, 0, "", "", type(exc).__name__)
        sampler = _Sampler(proc.pid, interval_s, on_sample)
        # A timed `Popen.wait` polls and stamps up to ~40 ms late, so a blocking wait in its own
        # thread takes the end stamp the moment the child is reaped.
        end_ns: list[int] = []

        def _wait() -> None:
            proc.wait()
            end_ns.append(time.monotonic_ns())

        waiter = threading.Thread(target=_wait, daemon=True)
        timed_out = False
        try:
            # Both starts sit inside the try: a thread that cannot start (address-space limit)
            # must still reach the group kill below, and its error propagates.
            sampler.start()
            waiter.start()
            waiter.join(timeout=timeout_s)
            if waiter.is_alive():
                timed_out = True
                _kill_group(proc.pid)
                waiter.join(timeout=_REAP_SECONDS)
            wall_ns = (end_ns[0] if end_ns else time.monotonic_ns()) - start
        finally:
            # A normal exit can leave workers behind; the group is the unit of cleanup. Reap the
            # leader so a failed start leaves no zombie either.
            _kill_group(proc.pid)
            proc.wait(timeout=_REAP_SECONDS)
            sampler.stop()
            if sampler.ident is not None:
                sampler.join(timeout=5)
        return Supervised(
            argv_t,
            proc.returncode,
            timed_out,
            wall_ns,
            sampler.peak,
            sampler.missed,
            _read_capped(out, max_output),
            _read_capped(err, max_output),
            None,
        )


def classify(run: Supervised) -> str:
    """The exit state of a process, from its exit code and whether the harness timed it out."""
    if run.timed_out:
        return TIMEOUT
    if run.launch_error is not None or run.returncode is None:
        return OTHER
    if run.returncode == 0:
        return OK
    if run.signal is not None:
        return SIGNAL
    if run.returncode == EXIT_CAPACITY:
        return REFUSED
    if run.returncode == EXIT_RUNTIME:
        return RUNTIME
    return OTHER


def _load_object(text: str) -> dict | None:
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def capacity_code(command: str, stdout: str, codes: Collection[str]) -> str:
    """The capacity code of an exit 5 from `validate` or `run`, else `CODE_UNAVAILABLE`.

    validate (B11): the first `messages[]` entry with severity `error` whose code is a capacity
    code. Other errors in the same payload are ignored here. run (B12): the top-level `code`, else
    `reason.code`. Either way a code outside `codes` is not trusted.
    """
    if command not in ("validate", "run"):
        raise ValueError(f"unknown command {command!r}")
    payload = _load_object(stdout)
    if payload is None:
        return CODE_UNAVAILABLE
    if command == "validate":
        messages = payload.get("messages")
        candidates = (
            [
                m.get("code")
                for m in messages
                if isinstance(m, dict) and m.get("severity") == "error"
            ]
            if isinstance(messages, list)
            else []
        )
    else:
        reason = payload.get("reason")
        candidates = [payload.get("code"), reason.get("code") if isinstance(reason, dict) else None]
    for code in candidates:
        if isinstance(code, str) and code in codes:
            return code
    return CODE_UNAVAILABLE
