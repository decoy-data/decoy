"""Reason codes of `decoy init`, declared once.

A sentry (`tests/sentry/cli_text/test_init_codes_declared.py`) fails on an `init.*` literal in any
other module under `decoy.cli`, so a code cannot be spelled two ways.
"""

from __future__ import annotations

from decoy._config_file import PIPELINE_SUFFIXES

HEADER_SUSPECT_CODE = "init.header_suspect"
OUTPUT_EXISTS = "init.output_exists"
OUTPUT_IS_INPUT = "init.output_is_input"
OUTPUT_KIND = "init.output_kind"
OUTPUT_KIND_CONFLICT = "init.output_kind_conflict"
OUTPUT_SYMLINK = "init.output_symlink"
REMOTE_SOURCE = "init.remote_source"
SCAN_FLAG_WITH_PRESET = "init.scan_flag_with_preset"
SCAN_FLAG_WITHOUT_SOURCE = "init.scan_flag_without_source"
SOURCE_EMPTY = "init.source_empty"
UNSAFE_NAME = "init.unsafe_name"

# The fixed texts of the two output-kind refusals. The suffix list is the loader's own table.
OUTPUT_KIND_TEXT = (
    f"-o must name a file that ends in {', '.join(PIPELINE_SUFFIXES)}, or be - for stdout."
)
OUTPUT_KIND_CONFLICT_TEXT = "--yaml writes YAML, but the -o file name ends in .decoy."


class ScaffoldError(Exception):
    """A `.decoy` scaffold that could not be written, or that failed its own check.

    `message` is fixed text or names a word of the language; it holds no table, column, note or
    value. `internal` is true when the fault is in the writer, not in the user's input.
    """

    def __init__(self, message: str, *, internal: bool) -> None:
        super().__init__(message)
        self.message = message
        self.internal = internal
