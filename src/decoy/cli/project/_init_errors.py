"""Reason codes of `decoy init`, declared once.

A sentry (`tests/sentry/cli_text/test_init_codes_declared.py`) fails on an `init.*` literal in any
other module under `decoy.cli`, so a code cannot be spelled two ways.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from decoy._safe_messages import SafeMessageError

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

EXTRA_SOURCE_IGNORED = "init.extra_source_ignored"
HEADER_SUSPECT_CODE = "init.header_suspect"
OUTPUT_EXISTS = "init.output_exists"
OUTPUT_IS_INPUT = "init.output_is_input"
OUTPUT_KIND = "init.output_kind"
OUTPUT_KIND_CONFLICT = "init.output_kind_conflict"
OUTPUT_SYMLINK = "init.output_symlink"
PRESET_COLUMNS_KEPT = "init.preset_columns_kept"
REMOTE_SOURCE = "init.remote_source"
SCAN_FLAG_WITHOUT_SOURCE = "init.scan_flag_without_source"
SOURCE_EMPTY = "init.source_empty"
UNSAFE_NAME = "init.unsafe_name"


class UnsupportedSourceError(SafeMessageError, ValueError):
    """A source file whose suffix `decoy init` cannot scaffold from. The text is typed."""


class PresetTemplateError(SafeMessageError, ValueError):
    """A bundled preset that `decoy init` cannot fill in. The text is typed."""


class ScaffoldError(SafeMessageError):
    """A `.decoy` scaffold that could not be written, or that failed its own check.

    The text is typed, fixed text or names a word of the language; it holds no table, column,
    note or value. `internal` is true when the fault is in the writer, not in the user's input.
    """

    def __init__(self, message: SafeText, *, internal: bool) -> None:
        super().__init__(message)
        self.internal = internal
