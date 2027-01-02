"""What a failed scan says and how it exits, for `scan`, `init` and every other scan."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from decoy._atomic import AtomicWriteError
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.cli.gate import source_file_refusal, source_line
from decoy.cli.scanning import _scan_text

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def scan_failure(exc: Exception) -> tuple[SafeText, str | None, int]:
    """The value-free message, reason code and exit of a failed scan, for any command that scans.

    A source file that the read refused is the caller's input: it reads as `validate` says it and
    exits 1. Every other failure shows the class only, never the exception text, and exits 3."""
    from decoy_engine import FixedWidthParseError
    from decoy_engine.profiling import ScanSourceError

    if isinstance(exc, FixedWidthParseError):
        # A line that does not match its layout is the caller's file: the same words as `validate`.
        said = source_line(exc, {}, Path(), None)
        if said is not None:
            return said, _failure_code(exc), exit_code_for(exc)
    refused = source_file_refusal(exc)
    if refused is not None:
        return refused, _failure_code(exc), EXIT_INPUT
    if isinstance(exc, AtomicWriteError):
        message = _scan_text.scan_failed_atomic(exc)
    elif isinstance(exc, ScanSourceError):
        message = _scan_text.scan_failed_table(exc.cause_class)
    else:
        message = _scan_text.scan_failed(exc)
    return message, _failure_code(exc), EXIT_RUNTIME


def _failure_code(exc: Exception) -> str | None:
    """The engine's reason code for the failure (`scan_source_failed` for a table that would not
    read, `unexpected_error` for an unclassified one). The adapter never reads the message."""
    # The one place that asks the engine for a reason is `_failure_reason`; the classifier is
    # total there, so an unclassified error maps to `unexpected_error`.
    from decoy.cli.run._error_text import failure_reason as _failure_reason

    record = _failure_reason(exc, exc).record
    return None if record is None else str(record.code)
