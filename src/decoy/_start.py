"""The process entry point: a stop while Decoy loads ends the process with its exit code.

Only the standard library is imported here, so the handler stands before the heavy imports. Nothing
has been made yet, so there is nothing to clean up: the process ends at once with 128 plus the
signal and no traceback. `ui.stop_signals.handled` takes over when the command starts.
"""

from __future__ import annotations

import os
import signal
import sys
from types import FrameType


def _end_at_once(signum: int, _frame: FrameType | None) -> None:
    os._exit(128 + signum)


# Read by `ui.stop_signals.handled`: this handler stands for the default one and gives way to it.
_end_at_once.replaces_default = True  # type: ignore[attr-defined]


def stop_early() -> None:
    """Handle the stop signals that still do what they do by default (`nohup` stays ignored)."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        signum = getattr(signal, name, None)  # no SIGHUP on Windows
        if signum is None:
            continue
        default = signal.default_int_handler if signum == signal.SIGINT else signal.SIG_DFL
        if signal.getsignal(signum) == default:
            signal.signal(signum, _end_at_once)


def stop_early_as_module() -> None:
    """For `python -m decoy`, whose first code of ours is the import of the package. A library
    import is no such process and changes nothing."""
    argv = sys.orig_argv
    asked = "-mdecoy" in argv or ["-m", "decoy"] in [argv[at : at + 2] for at in range(len(argv))]
    if sys.argv[:1] == ["-m"] and asked:
        stop_early()


def main() -> None:
    """The `decoy` console script."""
    stop_early()
    from decoy.__main__ import app

    app()
