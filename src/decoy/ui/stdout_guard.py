"""What happens when standard output cannot be written: a closed reader, a full disk, no descriptor.

The process entry point swaps `sys.stdout` for a guard. A failed write is recorded and dropped, so
the command runs to its end: files get published and no error arm mistakes the failure for its own.
The entry point then reports the loss once and exits with the runtime code.
"""

from __future__ import annotations

import contextlib
import io
import sys
from collections.abc import Iterator
from typing import TextIO

from decoy._safe_messages import fallback_text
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
        if text and not self.lost:
            if self.stream is None:
                self.lost = True
            else:
                try:
                    return self.stream.write(text)
                except OSError:
                    self.lost = True
        return len(text)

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


def _finish(guard: _Guard) -> bool:
    """Flush, take the guard off, and report a loss. True when output was lost."""
    guard.flush()
    if not guard.lost:
        sys.stdout = guard.stream  # type: ignore[assignment]
        return False
    # The stream still buffers the bytes it could not write. Close it, so the interpreter's own
    # flush at exit cannot fail on them and change the exit code.
    sys.stdout = io.StringIO()
    if guard.stream is not None:
        with contextlib.suppress(Exception):
            guard.stream.close()
    with contextlib.suppress(Exception):
        emit_crash_text(_LOST_AFTER_PUBLISH if _published else _LOST, hint=_HINT)
    with contextlib.suppress(Exception):
        sys.stderr.flush()
    return True


@contextlib.contextmanager
def reported(*, lost_exit: int, keep_exit: int) -> Iterator[None]:
    """Guard `sys.stdout` for one process run. When output was lost, the run ends with
    `lost_exit` whatever it was about to exit with, `keep_exit` (Ctrl-C) excepted."""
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
        interrupted = isinstance(ending, SystemExit) and ending.code == keep_exit
        if _finish(guard) and not interrupted:
            sys.exit(lost_exit)
