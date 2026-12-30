"""SIGTERM and SIGHUP end a `decoy` process the way Ctrl-C does.

Python turns SIGINT into `KeyboardInterrupt`, so every `finally` and context manager runs. SIGTERM
(a container stop, a CI cancel, `timeout`, `kill`) and SIGHUP (a closed terminal or SSH session)
end the interpreter at once and leave scratch files and staged outputs behind. `handled` gives all
three one handler around the process entry point. It is never installed for a library caller.

The pattern is the usual graceful shutdown: the first signal raises `KeyboardInterrupt` in the
main thread, and a later one is absorbed so the clean-up is not cut short. A first one that comes
while a clean-up is already running waits for it (`deferred`). Two further Ctrl-C end the process
at once, for a person who will not wait; while a delivery is held, two further signals of any kind
do that, and the first of them says so. A signal the parent ignored (`nohup`) or that already has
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
from typing import NoReturn

from decoy import _atomic

# Read from the loaded package and not imported: the package imports upward, which this may not.
_package = sys.modules["decoy"]

# The second further signal ends the process without waiting.
_FORCING = 2
# How long the parent of `run --all` waits for a child it told to stop.
_CHILD_WAIT_S = 60.0
_NO_LIMIT_S = 1e6  # eleven days; a larger one overflows the system's poll
_FINISHING = b"decoy: a delivery is being finished; one more signal ends it at once\n"

_received: int | None = None
_further_ctrl_c = 0
_deferring = 0  # how many clean-ups are running, in the main thread
_held_back = False  # whether the first signal is waiting for them
_reports: list[Callable[[], object]] | None = None  # what `handled` writes at its end
_finishing = False  # a delivery has begun: a first stop is recorded and not raised
_writing = False  # only the report is left: after a stop the signals go back to the system
_in_document = False  # the one document is on its way to stdout
_held_further = 0  # further signals while a delivery is held or a child is waited for
_waited_for: subprocess.Popen[str] | None = None  # the child of `run --all` that was told to stop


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
    for signum in _package._stop_signals():
        if signal.getsignal(signum) == _on_signal:
            signal.signal(signum, signal.SIG_DFL)


def raise_if_stopped() -> None:
    """Raise the interrupt again, where it may have been lost: a library replaced it (DuckDB
    does), or Python or a lazy import swallowed it."""
    if _received is not None:
        raise KeyboardInterrupt


def before_call() -> dict[str, NoReturn]:
    """`raise_if_stopped` for the last `**` of a call: after its other arguments are built and
    right before it runs. Adds no argument."""
    raise_if_stopped()
    return {}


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
def writing_document() -> Iterator[None]:
    """While the command's one document goes to stdout a first stop waits, so what reads it gets
    a whole one, and a second ends a process that nobody reads."""
    global _in_document
    before, _in_document = _in_document, True
    try:
        yield
    finally:
        _in_document = before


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
    global _received
    if _received is not None:
        _further(signum, _received)
        return
    _received = signum
    _first()


def _first() -> None:
    """The first stop: raised as an interrupt, unless something has to finish before it."""
    global _held_back
    if _in_document:
        return
    if _finishing:
        if _writing:
            _give_back()
    elif _deferring:
        _held_back = True
    else:
        raise KeyboardInterrupt


def _further(signum: int, first: int) -> None:
    """A signal after the first: it ends what nobody reads, counts towards a forced end while a
    delivery is held or a child is waited for, and towards the two Ctrl-C otherwise."""
    global _further_ctrl_c, _held_further
    if _in_document:
        os._exit(128 + first)
    child = _waited_for
    if child is not None or (_finishing and not _writing):
        _held_further += 1
        if _held_further >= _FORCING:
            _end_now(child, 128 + first)
        if child is not None:
            _pass_on(child, signum)  # the child says what it is doing
        else:
            with contextlib.suppress(OSError):
                os.write(2, _FINISHING)  # unbuffered: safe inside a handler
    elif signum == signal.SIGINT:
        _further_ctrl_c += 1
        if _further_ctrl_c >= _FORCING:
            os._exit(128 + signum)


def _end_now(child: subprocess.Popen[str] | None, status: int) -> None:
    """End this process at once, and first the child it waits for."""
    if child is not None:
        child.kill()
        with contextlib.suppress(OSError):
            os.waitpid(child.pid, 0)  # not `child.wait`: the interrupted wait may hold its lock
    os._exit(status)


def _is_default(handler: object, default: object) -> bool:
    """Also the handler that stands for the default while Decoy loads."""
    return handler == default or handler is _package._end_at_once


@contextlib.contextmanager
def handled() -> Iterator[None]:
    """Handle the stop signals around one process run, the one place that ends doing so.

    A process that got one exits with 128 plus the first signal, however the command ended, so a
    stopped run is never 0. The default actions come back first and the report is written after,
    so whoever flushes the streams outside this scope can be ended too."""
    global _received, _further_ctrl_c, _held_back, _reports, _finishing, _writing, _held_further
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    _received, _further_ctrl_c, _held_back = None, 0, False
    _finishing = _writing = False
    _held_further = 0
    reports = _reports = []
    replaced = {
        s: h for s, h in _package._stop_signals().items() if _is_default(signal.getsignal(s), h)
    }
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
    Here the child is told to stop and waited for, and what it wrote comes back: a stopped child
    may have delivered and says so. The stop stays recorded. None is started once one has come."""
    raise_if_stopped()
    with subprocess.Popen(list(cmd), stdout=subprocess.PIPE, text=True, env=dict(env)) as child:
        try:
            # With a timeout, `communicate` keeps what it had read when it is interrupted.
            out, _ = child.communicate(timeout=_NO_LIMIT_S)
        except KeyboardInterrupt:
            out = _end_child(child)
    return subprocess.CompletedProcess(cmd, child.returncode, out)


def _from_terminal() -> bool:
    """Whether a Ctrl-C reaches the child by itself: this is the terminal's foreground group."""
    try:
        return os.tcgetpgrp(sys.stdin.fileno()) == os.getpgrp()
    except (AttributeError, OSError, ValueError):
        return False


def _pass_on(child: subprocess.Popen[str], signum: int) -> None:
    """Tell the child of one signal this process got. A Ctrl-C the terminal sent it is not sent
    again, and it gets SIGTERM for the others unless that is ignored."""
    if signum == signal.SIGINT and _from_terminal():
        return
    ignored = signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
    child.send_signal(signum if ignored else signal.SIGTERM)


def _end_child(child: subprocess.Popen[str]) -> str:
    global _waited_for
    if sys.platform == "win32":
        child.kill()
        return child.communicate()[0]
    _waited_for = child
    try:
        _pass_on(child, _received or signal.SIGINT)
        return child.communicate(timeout=_CHILD_WAIT_S)[0]
    except subprocess.TimeoutExpired:
        child.kill()
        return child.communicate()[0]
    finally:
        _waited_for = None
