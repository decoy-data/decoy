"""AT-7 and AT-10 of PERF-GUIDE: the supervisor and its exit classification.

AT-7 runs fake children (python one-liners) through the real supervisor: wall time, the RSS of the
whole process tree, a fresh figure per run, and the group kill on timeout. AT-10 feeds the
classifier the exit codes and JSON envelopes the CLI produces (bindings B11 and B12 of the plan).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import psutil
import pytest
from scripts.bench import supervise as sup

CAPACITY = frozenset({"memory_budget_exceeded", "ooc_budget_too_small"})
MB = 1024 * 1024


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", textwrap.dedent(code)]


def _gone(pid: int) -> bool:
    """True when `pid` no longer runs. A zombie that nobody reaped counts as gone."""
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def _wait_for_file(path: Path, seconds: float = 20.0) -> str:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists() and path.read_text():
            return path.read_text()
        time.sleep(0.02)
    raise AssertionError(f"{path} was not written")


# Child: start a grandchild that holds `mb` MB (touched), wait until it says it is ready, then
# sleep `nap` seconds and exit. The grandchild sleeps on until the group kill reaches it.
_HOLDER = """
    import subprocess, sys, time
    grand = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; b = bytearray({mb} * 1024 * 1024); b[::4096] = b'x' * len(b[::4096]); "
         "print('ready', flush=True); import time; time.sleep(60)"],
        stdout=subprocess.PIPE,
    )
    grand.stdout.readline()
    time.sleep({nap})
"""


# --- AT-7 ------------------------------------------------------------------------------------


@pytest.mark.serial  # measures peak memory: other workers would skew it
def test_wall_time_and_tree_rss_include_the_grandchild():
    run = sup.supervise(_py(_HOLDER.format(mb=50, nap=0.4)), timeout_s=60, interval_s=0.02)
    assert run.returncode == 0 and not run.timed_out
    assert run.wall_ns >= 0.4 * 1e9
    assert run.peak_rss_bytes >= 50 * MB


@pytest.mark.serial  # a wall-clock bound: CPU load from other workers would slow it
def test_wall_time_stops_when_the_child_exits():
    # The end stamp must come from a blocking wait. CPython polls on a timed wait, with ticks near
    # 63, 113, 163 ms, so a 0.12 s child is stamped near 163 ms by the polling code.
    walls = [
        sup.supervise(["/bin/sleep", "0.12"], timeout_s=60, interval_s=0.02).wall_ns
        for _ in range(3)
    ]
    assert min(walls) >= 0.12 * 1e9
    # Load only adds time and the polling bug adds ~40 ms to every run, so the fastest run is the
    # fair witness: it stays red on the old code and ignores one slow run on a busy node.
    assert min(walls) < (0.12 + 0.030) * 1e9, [w / 1e9 for w in walls]


@pytest.mark.serial  # measures peak memory: other workers would skew it
def test_a_large_run_does_not_raise_the_next_figure():
    big = sup.supervise(_py(_HOLDER.format(mb=120, nap=0.3)), timeout_s=60, interval_s=0.02)
    small = sup.supervise(_py("import time; time.sleep(0.3)"), timeout_s=60, interval_s=0.02)
    assert big.peak_rss_bytes >= 120 * MB
    assert small.peak_rss_bytes < 100 * MB


@pytest.mark.serial  # a timeout bound on the wall clock: CPU load from other workers would skew it
def test_timeout_kills_the_whole_group(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    code = f"""
        import os, subprocess, sys, time
        g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        open({str(pidfile)!r}, "w").write(str(g.pid))
        time.sleep(60)
    """
    run = sup.supervise(_py(code), timeout_s=1.5, interval_s=0.05)
    grandchild = int(_wait_for_file(pidfile))
    assert run.timed_out
    assert run.wall_ns < 30 * 1e9
    assert sup.classify(run) == sup.TIMEOUT
    deadline = time.monotonic() + 5
    while not _gone(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(grandchild), "the grandchild outlived the group kill"


@pytest.mark.serial  # waits on a process group by the wall clock: CPU load from other workers would skew it
def test_a_normal_exit_still_cleans_up_a_left_over_grandchild(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    code = f"""
        import subprocess, sys
        g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        open({str(pidfile)!r}, "w").write(str(g.pid))
    """
    run = sup.supervise(_py(code), timeout_s=60, interval_s=0.05)
    grandchild = int(_wait_for_file(pidfile))
    assert run.returncode == 0
    deadline = time.monotonic() + 5
    while not _gone(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(grandchild)


@pytest.mark.serial  # waits on a process group by the wall clock: CPU load from other workers would skew it
def test_a_thread_that_cannot_start_still_kills_the_group(monkeypatch):
    # Under an address-space limit `Thread.start` raises after Popen succeeded. The child must not
    # outlive supervise(), and the error must propagate instead of becoming a result.
    spawned: list[int] = []
    real_popen = sup.subprocess.Popen

    class Recording(real_popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            spawned.append(self.pid)

    real_start = threading.Thread.start

    def failing_start(self):
        if getattr(self._target, "__name__", "") == "_wait":
            raise RuntimeError("can't start new thread")
        return real_start(self)

    monkeypatch.setattr(sup.subprocess, "Popen", Recording)
    monkeypatch.setattr(threading.Thread, "start", failing_start)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        sup.supervise(["/bin/sleep", "60"], timeout_s=60, interval_s=0.02)
    (pid,) = spawned
    deadline = time.monotonic() + 5
    while not _gone(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(pid), "the child outlived a failed thread start"


def test_the_child_runs_in_its_own_process_group():
    run = sup.supervise(
        _py("import os; print(os.getpgrp() == os.getpid())"), timeout_s=60, interval_s=0.05
    )
    assert run.stdout.strip() == "True"


def test_env_and_cwd_are_the_callers(tmp_path):
    env = {"PATH": os.environ.get("PATH", ""), "BENCH_X": "1"}
    run = sup.supervise(
        _py("import os; print(os.environ.get('BENCH_X'), os.environ.get('HOME'), os.getcwd())"),
        env=env,
        cwd=tmp_path,
        timeout_s=60,
    )
    bench_x, home, cwd = run.stdout.split()
    assert (bench_x, home) == ("1", "None")
    assert Path(cwd).resolve() == tmp_path.resolve()


def test_output_is_captured_and_capped():
    run = sup.supervise(
        _py("import sys; sys.stdout.write('a' * 3_000_000); sys.stderr.write('oops')"),
        timeout_s=60,
        max_output=1000,
    )
    assert len(run.stdout) == 1000
    assert run.stderr == "oops"


def test_the_callers_hook_runs_while_the_child_does(tmp_path):
    seen = tmp_path / "seen"
    child = _py(f"""
        import pathlib, time
        while not pathlib.Path({str(seen)!r}).exists():
            time.sleep(0.01)
    """)
    run = sup.supervise(child, timeout_s=60, interval_s=0.02, on_sample=seen.touch)
    assert run.returncode == 0


def test_a_missing_program_is_a_launch_failure():
    run = sup.supervise(["/no/such/program-xyz"], timeout_s=5)
    assert run.launch_error
    assert sup.classify(run) == sup.OTHER


# --- AT-10 -----------------------------------------------------------------------------------


def _run(returncode, *, timed_out=False, stdout=""):
    return sup.Supervised(
        argv=("x",),
        returncode=returncode,
        timed_out=timed_out,
        wall_ns=1,
        peak_rss_bytes=0,
        missed_samples=0,
        stdout=stdout,
        stderr="",
        launch_error=None,
    )


@pytest.mark.parametrize(
    ("run", "state"),
    [
        (_run(0), sup.OK),
        (_run(5), sup.REFUSED),
        (_run(3), sup.RUNTIME),
        (_run(-signal.SIGKILL), sup.SIGNAL),
        (_run(-signal.SIGSEGV), sup.SIGNAL),
        (_run(1), sup.OTHER),
        (_run(2), sup.OTHER),
        (_run(4), sup.OTHER),
        (_run(137), sup.OTHER),
        (_run(-signal.SIGKILL, timed_out=True), sup.TIMEOUT),
        (_run(0, timed_out=True), sup.TIMEOUT),
    ],
)
def test_exit_classification(run, state):
    assert sup.classify(run) == state


def test_a_signal_is_named_by_number():
    assert _run(-signal.SIGKILL).signal == signal.SIGKILL
    assert _run(0).signal is None
    assert _run(3).signal is None


def _validate(*messages):
    return json.dumps({"messages": list(messages)})


def test_validate_keeps_the_capacity_code_beside_another_error():
    out = _validate(
        {"code": "schema_mismatch", "severity": "error"},
        {"code": "memory_budget_exceeded", "severity": "error"},
    )
    assert sup.capacity_code("validate", out, CAPACITY) == "memory_budget_exceeded"


def test_validate_ignores_a_capacity_code_that_is_only_a_warning():
    out = _validate({"code": "memory_budget_exceeded", "severity": "warning"})
    assert sup.capacity_code("validate", out, CAPACITY) == sup.CODE_UNAVAILABLE


def test_validate_takes_the_first_capacity_error():
    out = _validate(
        {"code": "ooc_budget_too_small", "severity": "error"},
        {"code": "memory_budget_exceeded", "severity": "error"},
    )
    assert sup.capacity_code("validate", out, CAPACITY) == "ooc_budget_too_small"


def test_run_takes_the_top_level_code():
    out = json.dumps({"code": "memory_budget_exceeded", "reason": {"code": "other_code"}})
    assert sup.capacity_code("run", out, CAPACITY) == "memory_budget_exceeded"


def test_run_falls_back_to_the_reason_code():
    out = json.dumps({"reason": {"code": "ooc_budget_too_small"}})
    assert sup.capacity_code("run", out, CAPACITY) == "ooc_budget_too_small"


@pytest.mark.parametrize(
    "out",
    [
        json.dumps({"error": "the run ran out of memory."}),  # bare MemoryError shape
        json.dumps({"code": 7, "reason": "text"}),
        json.dumps([1, 2]),
        "not json at all",
        "",
        json.dumps({"messages": "nope"}),
    ],
)
def test_no_code_means_code_unavailable(out):
    assert sup.capacity_code("run", out, CAPACITY) == sup.CODE_UNAVAILABLE
    assert sup.capacity_code("validate", out, CAPACITY) == sup.CODE_UNAVAILABLE


def test_run_code_outside_the_registry_is_not_trusted():
    out = json.dumps({"code": "invented_code"})
    assert sup.capacity_code("run", out, CAPACITY) == sup.CODE_UNAVAILABLE


def test_unknown_command_is_refused():
    with pytest.raises(ValueError):
        sup.capacity_code("scan", "{}", CAPACITY)


def test_the_default_registry_is_the_engines_own():
    codes = sup.default_capacity_codes()
    assert codes and all(isinstance(c, str) for c in codes)
    first = sorted(codes)[0]
    assert sup.capacity_code("run", json.dumps({"code": first}), codes) == first


def test_a_mixed_set_of_runs_classifies_each_one():
    states = [sup.classify(r) for r in (_run(0), _run(0), _run(3), _run(5), _run(0))]
    assert states == [sup.OK, sup.OK, sup.RUNTIME, sup.REFUSED, sup.OK]


@pytest.mark.serial  # waits by the wall clock for a killed child to become a zombie
@pytest.mark.parametrize("alive", [False, True])
def test_a_refused_group_kill_passes_only_when_nothing_runs(monkeypatch, alive):
    def refuse(pgid, sig):
        raise PermissionError

    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True
    )
    if not alive:
        child.kill()  # not reaped yet, so the group holds one zombie
        deadline = time.monotonic() + 5
        while psutil.Process(child.pid).status() != psutil.STATUS_ZOMBIE:
            assert time.monotonic() < deadline
            time.sleep(0.02)
    monkeypatch.setattr(sup.os, "killpg", refuse)
    try:
        if alive:
            with pytest.raises(PermissionError):
                sup._kill_group(child.pid)
        else:
            sup._kill_group(child.pid)
    finally:
        child.kill()
        child.wait()


def test_a_member_whose_state_is_hidden_counts_as_running(monkeypatch):
    class Hidden:
        def __init__(self, pid):
            pass

        def status(self):
            raise psutil.AccessDenied

    monkeypatch.setattr(sup.psutil, "Process", Hidden)
    assert sup._group_alive(os.getpgid(0))
