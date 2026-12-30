"""What happens when standard output cannot be written: a closed reader, a full disk, no descriptor.

The process entry point swaps `sys.stdout` for a guard. A failed write is recorded and dropped, so
the command runs to its end: files get published and no error arm mistakes the failure for its own.
The entry point then reports the loss once and exits with the runtime code.
"""

from __future__ import annotations

import contextlib
import io
import sys
from collections.abc import Callable, Iterator
from typing import BinaryIO, TextIO

from decoy._safe_messages import fallback_text
from decoy.ui import stop_signals
from decoy.ui.output import emit_crash_text

_LOST = fallback_text("could not write to standard output.")
_LOST_AFTER_PUBLISH = fallback_text(
    "could not write to standard output; the run's output files are complete."
)
_HINT = fallback_text("check that the reader is still running and the disk is not full.")

_published = False


def note_outputs_published() -> None:
    """A run calls this once all of its output files are in place."""
    global _published
    _published = True


class _Guard:
    """`sys.stdout`, with write failures recorded instead of raised.

    `stream` is None when the process started with no standard output descriptor; every write
    is then a loss.
    """

    def __init__(self, stream: TextIO | None) -> None:
        self.stream = stream
        self.lost = False

    def write(self, text: str) -> int:
        # Click writes `b""` to ask whether a stream is binary: refuse bytes as a text stream does.
        if not isinstance(text, str):
            raise TypeError("write() argument must be str")
        if text and not self.lost and not stop_signals.silenced():
            if self.stream is None:
                self.lost = True
            else:
                try:
                    return self.stream.write(text)
                except OSError:
                    self.lost = True
        return len(text)

    @property
    def buffer(self) -> _BinaryGuard:
        """The binary side, with the same record of losses: Click writes through it when the
        text encoding is ASCII."""
        if self.stream is None:
            raise AttributeError("buffer")
        return _BinaryGuard(self, self.stream.buffer)

    def flush(self) -> None:
        if self.stream is None or self.lost:
            return
        try:
            self.stream.flush()
        except OSError:
            self.lost = True

    def isatty(self) -> bool:
        return self.stream is not None and self.stream.isatty()

    def fileno(self) -> int:
        if self.stream is None:
            raise io.UnsupportedOperation("fileno")
        return self.stream.fileno()

    @property
    def encoding(self) -> str:
        return "utf-8" if self.stream is None else self.stream.encoding

    @property
    def errors(self) -> str:
        return "strict" if self.stream is None else str(self.stream.errors)

    def __getattr__(self, name: str) -> object:
        return getattr(self.stream, name)


class _BinaryGuard:
    """The buffer under the guarded stream; a failed write counts against the same guard."""

    def __init__(self, owner: _Guard, buffer: BinaryIO) -> None:
        self.owner = owner
        self.raw_buffer = buffer

    def write(self, data: bytes) -> int:
        # Click writes `""` to ask whether a stream is text: refuse it as a binary stream does.
        if not isinstance(data, bytes | bytearray | memoryview):
            raise TypeError("a bytes-like object is required")
        if not self.owner.lost and not stop_signals.silenced():
            try:
                taken = self.raw_buffer.write(data)
            except OSError:
                self.owner.lost = True
            else:
                # An unbuffered or non-blocking stream may take part of it, or none (`None`),
                # without raising. Nothing above retries, so the rest is lost.
                if taken is None or taken < memoryview(data).nbytes:
                    self.owner.lost = True
        return memoryview(data).nbytes

    def flush(self) -> None:
        if not self.owner.lost:
            try:
                self.raw_buffer.flush()
            except OSError:
                self.owner.lost = True

    def __getattr__(self, name: str) -> object:
        return getattr(self.raw_buffer, name)


def drop_stream(name: str, stream: TextIO | None) -> None:
    """Replace `sys.stdout` or `sys.stderr` with a memory buffer and close the failed stream.

    It still holds the bytes it could not write. Left open, the interpreter's flush at exit
    fails on them, prints the error and exits 120.
    """
    setattr(sys, name, io.StringIO())
    if stream is not None:
        with contextlib.suppress(Exception):
            stream.close()


def drop_dead_streams() -> None:
    """After SIGHUP the terminal is gone. Left alone, the interpreter's flush at exit fails on
    what could not be written and replaces the exit status with 120. A stream that was closed
    before the start is absent and has nothing to flush."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        try:
            if stream is not None:
                stream.flush()
        except (OSError, ValueError):
            drop_stream(name, stream)


def _finish(guard: _Guard) -> bool:
    """Flush, take the guard off, and report a loss. True when output was lost."""
    guard.flush()
    if not guard.lost:
        sys.stdout = guard.stream  # type: ignore[assignment]
        return False
    drop_stream("stdout", guard.stream)
    with contextlib.suppress(Exception):
        emit_crash_text(_LOST_AFTER_PUBLISH if _published else _LOST, hint=_HINT)
    with contextlib.suppress(Exception):
        sys.stderr.flush()
    return True


@contextlib.contextmanager
def reported(*, lost_exit: int, keep_exit: Callable[[], int]) -> Iterator[None]:
    """Guard `sys.stdout` for one process run. When output was lost, the run ends with
    `lost_exit` whatever it was about to exit with, the exit of a stopped run excepted
    (`keep_exit`, read at the end because the signal says which it is)."""
    global _published
    _published = False
    guard = _Guard(sys.stdout)
    sys.stdout = guard  # type: ignore[assignment]
    ending: BaseException | None = None
    try:
        yield
    except BaseException as exc:
        ending = exc
        raise
    finally:
        interrupted = isinstance(ending, SystemExit) and ending.code == keep_exit()
        if _finish(guard) and not interrupted:
            sys.exit(lost_exit)
