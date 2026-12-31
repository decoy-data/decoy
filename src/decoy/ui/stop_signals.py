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
exit code says which signal came. While a command's one document or its stop report is on the way
out, the first signal waits and a second ends the process with the first one's status.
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
from typing import IO, NoReturn

from decoy import _atomic

# Read from the loaded package and not imported: the package imports upward, which this may not.
_package = sys.modules["decoy"]

# The second further signal ends the process without waiting.
_FORCING = 2
# How long the parent of `run --all` waits for a child it told to stop.
_CHILD_WAIT_S = 60.0
_DRAIN_S = 5.0  # for the last of an ended child's output
_FINISHING = b"decoy: a delivery is being finished; one more signal ends it at once\n"
_CUT = b"decoy: stopped again while writing; the output is not complete\n"

_received: int | None = None
_further_ctrl_c = 0
_deferring = 0  # how many clean-ups are running, in the main thread
_held_back = False  # whether the first signal is waiting for them
_reports: list[Callable[[], object]] | None = None  # what `handled` writes at its end
_finishing = False  # a delivery has begun: a first stop is recorded and not raised
_writing = False  # only the report is left: after a stop, a further signal ends the process
_in_document = False  # the one document is on its way to stdout
_sending = False  # a message is on its way out, and a first stop may end that
_held_further = 0  # further signals while a delivery is held or a child is waited for
# The child of `run --all` that was told to stop, and this process's end of its pipe.
_waited_for: tuple[subprocess.Popen[str], int | None] | None = None
# In such a child: the parent's stops, read from the pipe and not yet handled.
_told: list[int] = []
_obeying = False
_STOP_FD = "_PARENT_STOP_FD"  # names the read end the child inherits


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


@contextlib.contextmanager
def interruptible() -> Iterator[None]:
    """Around a send, once the outcome of the run is fixed. A first stop is recorded as ever
    and raised here to end the send, whatever the run holds. The caller catches it and goes on,
    so the run reports as usual and still exits by the signal."""
    global _sending
    _sending = True
    try:
        yield
    finally:
        _sending = False


def _say(line: bytes) -> None:
    """One fixed line on stderr from inside a handler; lost if stderr would block."""
    with contextlib.suppress(OSError, AttributeError):
        blocking = os.get_blocking(2)
        os.set_blocking(2, False)
        try:
            os.write(2, line)
        finally:
            os.set_blocking(2, blocking)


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
    if _sending:
        raise KeyboardInterrupt
    if _in_document or _finishing:
        return
    if _deferring:
        _held_back = True
    else:
        raise KeyboardInterrupt


def _further(signum: int, first: int) -> None:
    """A signal after the first: it ends what nobody reads, counts towards a forced end while a
    delivery is held or a child is waited for, and towards the two Ctrl-C otherwise."""
    global _further_ctrl_c, _held_further
    if _in_document or _writing:
        _say(_CUT)
        os._exit(128 + first)
    waited = _waited_for
    if waited is not None or _finishing:
        _held_further += 1
        if _held_further >= _FORCING:
            _end_now(waited, 128 + first)
        if waited is not None:
            _tell(waited[1], signum)  # the child says what it is doing
        else:
            _say(_FINISHING)
    elif signum == signal.SIGINT:
        _further_ctrl_c += 1
        if _further_ctrl_c >= _FORCING:
            os._exit(128 + signum)


def _end_now(waited: tuple[subprocess.Popen[str], int | None] | None, status: int) -> None:
    """End this process at once, and first the child it waits for."""
    if waited is not None:
        child = waited[0]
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
    global _deferring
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
        if _obeying:  # what came while this process got ready is recorded, not raised
            _deferring += 1
            signal.signal(signal.SIGUSR1, _on_wake)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, [signal.SIGUSR1])  # a launcher's mask
            _on_wake(signal.SIGUSR1, None)
            _deferring, _held_back = _deferring - 1, False
        yield
    except BaseException:
        if _received is None:
            raise
    finally:
        _reports, _atomic.uninterrupted = None, hold
        _writing = _writing or _received is not None
        with contextlib.suppress(Exception):  # a report that fails leaves the exit as it is
            for report in reports:
                report()
        stopped = _received is not None
        for signum, handler in replaced.items():
            signal.signal(signum, signal.SIG_DFL if stopped else handler)  # type: ignore[arg-type]
    if _received is not None:
        status = 128 + _received
        sys.exit(status)


def obey_parent() -> None:
    """In a child of `run --all`, before the app is imported: the terminal's and the group's
    signals are the parent's to pass on, so they are ignored here, and the parent's stops are
    read from its pipe. A byte is a stop and names the signal; the end of the pipe says the
    parent is gone, which is one stop too."""
    global _obeying
    named = os.environ.pop(_STOP_FD, None)
    if named is None:
        return
    fd = int(named)
    os.set_inheritable(fd, False)
    _obeying = True
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)  # until `handled` stands
    for signum in _package._stop_signals():
        signal.signal(signum, signal.SIG_IGN)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, _package._stop_signals())
    threading.Thread(target=_listen, args=(fd,), daemon=True).start()


def _listen(fd: int) -> None:
    """Read and wake, nothing else: the handler in the main thread decides."""
    main = threading.main_thread().ident
    assert main is not None
    while True:
        try:
            byte = os.read(fd, 1)
        except OSError:
            byte = b""
        _told.append(byte[0] if byte else signal.SIGTERM)
        signal.pthread_kill(main, signal.SIGUSR1)
        if not byte:
            return


def _on_wake(_signum: int, frame: FrameType | None) -> None:
    while _told:
        _on_signal(_told.pop(0), frame)


def _tell(pipe: int | None, signum: int) -> None:
    """Send the child one stop; a child that is gone needs none."""
    if pipe is not None:
        with contextlib.suppress(OSError):
            os.write(pipe, bytes([signum]))


@contextlib.contextmanager
def _channel(
    env: Mapping[str, str],
) -> Iterator[tuple[dict[str, str], tuple[int, ...], int | None]]:
    """The child's environment, what it inherits and this end of its stop pipe (none on
    Windows)."""
    if sys.platform == "win32":
        yield dict(env), (), None
        return
    read, write = os.pipe()
    try:
        yield {**env, _STOP_FD: str(read)}, (read,), write
    finally:
        os.close(read)
        os.close(write)


@contextlib.contextmanager
def _group_signals_held() -> Iterator[None]:
    """For the moment a child is started: it inherits the mask, so a signal of the group waits
    until it ignores it (`obey_parent`) instead of ending it with a traceback."""
    if sys.platform == "win32":
        yield
        return
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, _package._stop_signals())
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def run_child(cmd: Sequence[str], *, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a child CLI process, capturing its standard output.

    It stays in this process group, so the terminal suspends and resumes both, and it takes its
    stops from a pipe (`obey_parent`). `subprocess.run` would kill it outright on an interrupt,
    so it would clean nothing up. Here it is told to stop and waited for, and what it wrote comes
    back: a stopped child may have delivered and says so. A thread collects the output, so the
    wait ends with the child, whatever else still holds that pipe. The stop stays recorded.
    None starts once one has come."""
    raise_if_stopped()
    child: subprocess.Popen[str] | None = None
    lines: list[str] = []
    reader: threading.Thread | None = None
    with _channel(env) as (given, inherited, pipe):
        try:
            with deferred(), _group_signals_held():  # known, and deaf to its group, first
                child = subprocess.Popen(
                    list(cmd), stdout=subprocess.PIPE, text=True, env=given, pass_fds=inherited
                )
                reader = threading.Thread(target=_collect, args=(child.stdout, lines), daemon=True)
                reader.start()
            child.wait()
        except KeyboardInterrupt:
            if child is None:
                raise
            _end_child(child, pipe)
    if reader is not None:
        reader.join(_DRAIN_S)  # at once, unless something else still holds the pipe
    return subprocess.CompletedProcess(cmd, child.returncode, "".join(lines))


def _collect(stream: IO[str], into: list[str]) -> None:
    with contextlib.suppress(OSError, ValueError):
        for line in stream:
            into.append(line)


def _end_child(child: subprocess.Popen[str], pipe: int | None) -> None:
    global _waited_for
    if pipe is None:  # Windows
        child.kill()
        child.wait()
        return
    _waited_for = child, pipe
    try:
        _tell(pipe, _received or signal.SIGINT)
        child.wait(timeout=_CHILD_WAIT_S)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()  # the direct child only: it is gone once it is killed
    finally:
        _waited_for = None
