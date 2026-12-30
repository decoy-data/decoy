"""SIGTERM and SIGHUP end a `decoy` process the way Ctrl-C does.

Python turns SIGINT into `KeyboardInterrupt`, so every `finally` and context manager runs. SIGTERM
(a container stop, a CI cancel, `timeout`, `kill`) and SIGHUP (a closed terminal or SSH session)
end the interpreter at once and leave scratch files and staged outputs behind. `handled` gives all
three one handler around the process entry point. It is never installed for a library caller.

The pattern is the usual graceful shutdown: the first signal raises `KeyboardInterrupt` in the
main thread, and a later one is absorbed so the clean-up is not cut short. A first one that comes
while a clean-up is already running waits for it (`deferred`). Two further Ctrl-C end the process
at once, for a person who will not wait. A signal the parent ignored (`nohup`) or that already has
a handler is left alone.

A stop is delivered as an interrupt. Where it arrives, the command cleans up and ends. Where a
library swallows it, the command may finish, with its output complete and as usual. Either way the
exit code says which signal came. Once the command is over, the signals go back to the system
before anything more is written, so a second one ends a process that blocks on a full pipe.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from functools import partial
from types import FrameType

from decoy import _atomic

# The second further Ctrl-C ends the process without waiting.
_FORCING_CTRL_C = 2

_received: int | None = None
_further_ctrl_c = 0
_deferring = 0  # how many clean-ups are running, in the main thread
_held_back = False  # whether the first signal is waiting for them
_reports: list[Callable[[], object]] | None = None  # what `handled` writes at its end
_finishing = False  # a delivery has begun: a first stop is recorded and not raised
_writing = False  # only the report is left: after a stop the signals go back to the system


def received() -> int | None:
    """The first stop signal this process got, or None."""
    return _received


def forget() -> None:
    """The process run is over and its exit decided, so a caller that catches the `SystemExit`
    carries no stop into a later call."""
    global _received
    _received = None


def finish_command() -> None:
    """From here on a first stop is only recorded. What the command has begun to deliver it also
    finishes and reports, so its report is what is on disk; `handled` still exits by the signal."""
    global _finishing
    _finishing = True


def writing_report() -> None:
    """Call when nothing but telling the outcome is left to do. From a stop on, a further signal
    then ends a process that blocks on its output or on a notification."""
    global _writing
    _writing = True
    if _received is not None:
        _give_back()


def _give_back() -> None:
    for signum in _defaults():
        if signal.getsignal(signum) == _on_signal:
            signal.signal(signum, signal.SIG_DFL)


def raise_if_stopped() -> None:
    """Raise the interrupt again, where it may have been lost: a library replaced it (DuckDB
    does), or Python or a lazy import swallowed it."""
    if _received is not None:
        raise KeyboardInterrupt


def report_pending() -> bool:
    """Whether a report of the stop is already waiting for the end."""
    return bool(_reports)


def report_last(write: Callable[[], None]) -> None:
    """Write the report of a stopped run when the command is over, or now outside `handled`. It
    runs in the caller's context, so it shows the command line as the command would."""
    if _reports is None:
        write()
    else:
        _reports.append(partial(contextvars.copy_context().run, write))


@contextlib.contextmanager
def deferred() -> Iterator[None]:
    """Hold a first stop signal back while the body cleans up, then raise it.

    A clean-up that is interrupted half way is not run again, so what it owned stays behind."""
    global _deferring, _held_back
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    _deferring += 1
    try:
        yield
    finally:
        _deferring -= 1
        if _held_back and not _deferring:
            _held_back = False
            raise KeyboardInterrupt


@contextlib.contextmanager
def cleanup_scopes() -> Iterator[contextlib.ExitStack]:
    """An `ExitStack` whose unwinding a first stop signal waits for."""
    stack = contextlib.ExitStack()
    try:
        yield stack
    except BaseException:
        with deferred():
            if not stack.__exit__(*sys.exc_info()):
                raise
    else:
        with deferred():
            stack.close()


def _on_signal(signum: int, _frame: FrameType | None) -> None:
    global _received, _further_ctrl_c, _held_back
    if _received is None:
        _received = signum
        if _finishing:
            if _writing:
                _give_back()
            return
        if _deferring:
            _held_back = True
            return
        raise KeyboardInterrupt
    if signum == signal.SIGINT:
        _further_ctrl_c += 1
        if _further_ctrl_c >= _FORCING_CTRL_C:
            os._exit(128 + signum)


def _defaults() -> dict[int, object]:
    """Each handled signal with the handler it has when nobody changed it."""
    found: dict[int, object] = {
        signal.SIGINT: signal.default_int_handler,
        signal.SIGTERM: signal.SIG_DFL,
    }
    if hasattr(signal, "SIGHUP"):  # not on Windows
        found[signal.SIGHUP] = signal.SIG_DFL
    return found


def _is_default(handler: object, default: object) -> bool:
    """Also the handler of `decoy._start`, which stands for the default while Decoy loads."""
    return handler == default or getattr(handler, "replaces_default", False)


@contextlib.contextmanager
def handled() -> Iterator[None]:
    """Handle the stop signals around one process run, the one place that ends doing so.

    A process that got one exits with 128 plus the first signal, however the command ended, so a
    stopped run is never 0. The default actions come back first and the report is written after,
    so whoever flushes the streams outside this scope can be ended too."""
    global _received, _further_ctrl_c, _held_back, _reports, _finishing, _writing
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    _received, _further_ctrl_c, _held_back = None, 0, False
    _finishing = _writing = False
    reports = _reports = []
    replaced = {s: h for s, h in _defaults().items() if _is_default(signal.getsignal(s), h)}
    for signum in replaced:
        signal.signal(signum, _on_signal)
    hold, _atomic.uninterrupted = _atomic.uninterrupted, deferred
    try:
        yield
    except BaseException:
        if _received is None:
            raise
    finally:
        _reports, _atomic.uninterrupted = None, hold
        for signum, handler in replaced.items():
            stopped = _received is not None
            signal.signal(signum, signal.SIG_DFL if stopped else handler)  # type: ignore[arg-type]
        with contextlib.suppress(Exception):  # a report that fails leaves the exit as it is
            for report in reports:
                report()
    if _received is not None:
        status = 128 + _received
        sys.exit(status)


def run_child(cmd: Sequence[str], *, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a child CLI process, capturing its standard output.

    `subprocess.run` kills the child outright on an interrupt, so it would clean nothing up.
    Here the child is told to stop and waited for."""
    with subprocess.Popen(list(cmd), stdout=subprocess.PIPE, text=True, env=dict(env)) as child:
        try:
            out, _ = child.communicate()
        except KeyboardInterrupt:
            _end_child(child)
            raise
    return subprocess.CompletedProcess(cmd, child.returncode, out)


def _end_child(child: subprocess.Popen[str]) -> None:
    if sys.platform == "win32":
        child.kill()
        return
    # SIGTERM, not the signal received: a terminal's Ctrl-C has reached the child already, and a
    # second SIGINT from here would count towards its forced end.
    ignored = signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
    child.send_signal((_received or signal.SIGINT) if ignored else signal.SIGTERM)
    child.communicate()
