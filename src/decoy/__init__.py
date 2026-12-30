"""decoy - data masking and synthetic generation CLI, plus a thin library API.

The CLI is a thin terminal wrapper around decoy_engine. All data logic
lives in decoy_engine; this package only handles command parsing,
terminal UX, and forwarding work to the engine.

S6 (OSS-launch, 2026-07-18): `decoy.mask()` / `decoy.scan()` are the
library one-liner equivalents of `decoy run` / `decoy scan`,
for `import decoy; decoy.mask(...)` without shelling out to the CLI. See
`decoy.api` for the implementation -- `mask` wraps the engine entrypoint `decoy run` calls, and
`scan` calls the one shared function behind `decoy scan` and returns its `scan-set/v1` document.

`mask` / `scan` are resolved lazily (module `__getattr__`, PEP 562) so a
bare `import decoy` (e.g. just reading `__version__`) does not eagerly
pull in typer/pandas/pyarrow/decoy_engine.
"""

import os
import signal
import sys
from importlib import import_module
from types import FrameType

from decoy._version import __version__ as __version__

# A stop while Decoy loads ends the process with its exit code. Nothing has been made yet, so there
# is nothing to clean up: 128 plus the signal at once, and no traceback. The handler stands here,
# before any heavy import; `ui.stop_signals.handled` takes over when the command starts.


def _end_at_once(signum: int, _frame: FrameType | None) -> None:
    os._exit(128 + signum)


def _stop_signals() -> dict[int, object]:
    """Each stop signal of this system with the handler it has when nobody changed it."""
    found: dict[int, object] = {
        signal.SIGINT: signal.default_int_handler,
        signal.SIGTERM: signal.SIG_DFL,
    }
    if hasattr(signal, "SIGHUP"):  # not on Windows
        found[signal.SIGHUP] = signal.SIG_DFL
    return found


def _stop_early() -> None:
    """Handle the stop signals that still do what they do by default (`nohup` stays ignored)."""
    for signum, default in _stop_signals().items():
        if signal.getsignal(signum) == default:
            signal.signal(signum, _end_at_once)


def _stop_early_as_module() -> None:
    """For `python -m decoy`, whose first code of ours is the import of the package. A library
    import is no such process and changes nothing."""
    at = len(sys.orig_argv) - len(sys.argv)  # where the interpreter's own `-m` operand stands
    if sys.argv[:1] == ["-m"] and sys.orig_argv[at : at + 1] in (["decoy"], ["-mdecoy"]):
        _stop_early()


def _console_script() -> None:
    """The `decoy` console script. The app is imported by name, after the handler stands."""
    _stop_early()
    import_module("decoy.__main__").app()


_stop_early_as_module()

_LAZY_API = frozenset(
    {
        "mask",
        "scan",
        "MaskSecretConfigError",
        "ConfigValidationError",
        "UnsupportedCloudEndpointError",
        "PreScanWarning",
        "PreScanBlockedError",
        "PreScanFailedError",
    }
)


def __getattr__(name: str):
    if name in _LAZY_API:
        from decoy import api

        return getattr(api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY_API)
