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

A stopped process commits and publishes nothing more: the gate of `decoy._atomic`, which every
publisher passes, refuses, and standard output takes only the report of the stop. Once the clean-up
is over, that report gives the signals back to the system, so a second one ends a process that
blocks on a full pipe.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Iterator, Mapping, Sequence
from types import FrameType

from decoy import _atomic

# The second further Ctrl-C ends the process without waiting.
_FORCING_CTRL_C = 2

_received: int | None = None
_further_ctrl_c = 0
_deferring = 0  # how many clean-ups are running, in the main thread
_held_back = False  # whether the first signal is waiting for them
_replaced: dict[int, object] = {}  # the handlers `handled` installed over
_reporting = 0  # how many reports of the stop are being written
_following = 0  # how many writes are completing a delivery that happened before the stop


def received() -> int | None:
    """The first stop signal this process got, or None."""
    return _received


def raise_if_stopped() -> None:
    """Raise the interrupt again where it was lost. A run that was told to stop must not go on
    to commit or publish, nor report success."""
    if _received is not None:
        raise KeyboardInterrupt


def silenced() -> bool:
    """Whether standard output takes no more writes: stopped, and this is not the report of it."""
    return _received is not None and not _reporting


def _release() -> None:
    """Once stopped and cleaned up, a further signal ends the process as the system would."""
    if _received is None or _deferring:
        return
    for signum in _replaced:
        signal.signal(signum, signal.SIG_DFL)


@contextlib.contextmanager
def reporting() -> Iterator[None]:
    """Around the report of how a run ended. Its writes are not commits, and after a stop they
    reach standard output. Call it only when the clean-up is over."""
    global _reporting
    _release()
    _reporting += 1
    try:
        yield
    finally:
        _reporting -= 1


@contextlib.contextmanager
def following_a_delivery() -> Iterator[None]:
    """Around writes that complete a delivery already made (its evidence), which a stop that came
    after it must not leave half done."""
    global _following
    _following += 1
    try:
        yield
    finally:
        _following -= 1


def _refuse_to_commit() -> None:
    if not _reporting and not _following:
        raise_if_stopped()


@contextlib.contextmanager
def after_native_work() -> Iterator[None]:
    """Around a call into native code: a stop signal that arrived during it ends the run here.

    A library may take the interrupt and go on, or turn it into its own error. DuckDB does."""
    try:
        yield
    finally:
        raise_if_stopped()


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


@contextlib.contextmanager
def handled() -> Iterator[None]:
    """Handle the stop signals around one process run.

    A process that got one exits with 128 plus the first signal, however the interrupt came out,
    so a stopped run never reports success. The handlers stay once a signal has arrived, so a late
    one cannot cut the interpreter's own clean-up short."""
    global _received, _further_ctrl_c, _held_back, _replaced, _reporting, _following
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    _received, _further_ctrl_c, _held_back, _reporting, _following = None, 0, False, 0, 0
    _replaced = {s: h for s, h in _defaults().items() if signal.getsignal(s) == h}
    for signum in _replaced:
        signal.signal(signum, _on_signal)
    gate, _atomic.commit_gate = _atomic.commit_gate, _refuse_to_commit
    try:
        yield
    except BaseException:
        if _received is None:
            raise
    finally:
        _atomic.commit_gate = gate
        if _received is None:
            for signum, handler in _replaced.items():
                signal.signal(signum, handler)  # type: ignore[arg-type]
    if _received is not None:
        from decoy.ui.stdout_guard import drop_dead_streams

        _release()
        drop_dead_streams()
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
