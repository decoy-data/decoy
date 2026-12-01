"""Reason codes of `decoy init`, declared once.

A sentry (`tests/sentry/cli_text/test_init_codes_declared.py`) fails on an `init.*` literal in any
other module under `decoy.cli`, so a code cannot be spelled two ways.
"""

from __future__ import annotations

HEADER_SUSPECT_CODE = "init.header_suspect"
OUTPUT_EXISTS = "init.output_exists"
OUTPUT_IS_INPUT = "init.output_is_input"
OUTPUT_SYMLINK = "init.output_symlink"
REMOTE_SOURCE = "init.remote_source"
SCAN_FLAG_WITH_PRESET = "init.scan_flag_with_preset"
SCAN_FLAG_WITHOUT_SOURCE = "init.scan_flag_without_source"
SOURCE_EMPTY = "init.source_empty"
UNSAFE_NAME = "init.unsafe_name"
