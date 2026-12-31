"""The `format` and `layout` keys an evidence manifest writes beside a file's path."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy.cli.io._targets import TargetFormatError, is_target_format, resolve_target_format


def _keys(fmt: str, layout: object) -> dict[str, Any]:
    keys: dict[str, Any] = {"format": fmt}
    if fmt == "fixed_width" and layout is not None:
        keys["layout"] = layout
    return keys


def target_format_keys(table: str, tgt: Mapping[str, Any]) -> dict[str, Any]:
    """The keys of a file target; none for any other target.

    A target the writer would have refused (suffix contradiction) cannot reach here after a
    successful run; if one does, the entry has no format (`report diff` refuses it) rather than
    failing a finished run.
    """
    if tgt.get("type", "file") != "file":
        return {}
    try:
        fmt = resolve_target_format(table, tgt)
    except TargetFormatError:
        # Cannot fire after a run: the gate refuses these targets before any source is read.
        return {}
    return _keys(fmt, tgt.get("layout"))


def source_format_keys(source: Mapping[str, Any]) -> dict[str, Any]:
    """The keys of a file source, as the pipeline declares them; none for any other source."""
    fmt = source.get("format")
    if source.get("type", "file") != "file" or not is_target_format(fmt):
        return {}
    return _keys(str(fmt), source.get("layout"))
