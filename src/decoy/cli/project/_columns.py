"""The YAML text `decoy init` writes: scalars, short notes, the scan scaffold renderer.

Split from `cli/init.py`, which re-imports these names (its tests reach them there).
`render_scaffold` is the one emitter of the scan scaffold: each block goes through
`yaml.safe_dump`, so no value is quoted by hand. Comments sit between the blocks (PyYAML would
drop them) and every name in a comment goes through `comment_text`.
"""

from __future__ import annotations

import json as _json
import re
import sys
import textwrap
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import yaml

from decoy._safe_messages import SafeMessageError
from decoy.cli.project import _init_text
from decoy.cli.project._init_errors import UNSAFE_NAME

if TYPE_CHECKING:
    pass

# C0, DEL, C1 and the Unicode line separators: any of them can end a YAML comment line early.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class UnsafeNameError(SafeMessageError, ValueError):
    """A name or note holds a control character. The text is fixed and names nothing."""

    code = UNSAFE_NAME

    def __init__(self) -> None:
        super().__init__(_init_text.unsafe_name())


def check_text(*values: object) -> None:
    """Raise `UnsafeNameError` when any text holds a control character."""
    if any(isinstance(v, str) and _CONTROL.search(v) for v in values):
        raise UnsafeNameError


def comment_text(template: str, **names: str) -> str:
    """One comment line: each name is rendered with `json.dumps`, so it cannot start a new line."""
    check_text(*names.values())
    return "# " + template.format(**{k: _json.dumps(v) for k, v in names.items()})


def yaml_quote(value: str) -> str:
    """Quote a string for the hand-emitted YAML.

    Single-quoted style matches the bundled templates. Single quotes
    inside the value are escaped by doubling, per the YAML 1.1 spec
    section 5.3.2 (single-quoted scalars).
    """
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def _dump(data: Mapping[str, Any] | list[Mapping[str, Any]], indent: int = 0) -> str:
    # `width` is a wrap threshold, not a limit: a larger one keeps every scalar on its own line,
    # so a note can end the first line of an entry without cutting a name.
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, width=sys.maxsize)
    return textwrap.indent(text, " " * indent)


def check_names(config: Mapping[str, Any]) -> None:
    """Every name and path the scaffold prints. Dialect values (a tab delimiter) are not names."""
    for block in ("sources", "targets"):
        for name, entry in config[block].items():
            check_text(name, entry.get("path"))
    for table in config["tables"]:
        check_text(table["name"], *(c["name"] for c in table["columns"]))


def render_scaffold(
    config: Mapping[str, Any], notes: Mapping[tuple[str, str], str], *, header: str
) -> str:
    """The scan scaffold YAML: `header` comment lines, then each block of `config` in order.

    A column's short note ends the `- name:` line of its entry, two spaces after the name; a
    table's `(table, "")` note is the line above its `- name:`.
    Raises `UnsafeNameError` when any name, value or note holds a control character.
    """
    check_names(config)
    for note in notes.values():
        check_text(note)
    out = [header, "\n", _dump({"version": config["version"]}), "\n"]
    out += [_dump({"global_settings": config["global_settings"]}), "\n"]
    out += [_dump({"sources": config["sources"]}), "\n", "tables:\n"]
    for table in config["tables"]:
        name = table["name"]
        if (name, "") in notes:
            out.append(f"  # {notes[(name, '')]}\n")
        out.append("  - " + _dump({"name": name}).lstrip())
        out.append("    columns:\n")
        for entry in table["columns"]:
            dumped = _dump([dict(entry)], 6)
            beside = notes.get((name, entry["name"]))
            if beside:
                first, _, rest = dumped.partition("\n")
                dumped = f"{first}  # {beside}\n{rest}"
            out.append(dumped)
    out.append("\n")
    if config.get("relationships"):
        out += [_dump({"relationships": config["relationships"]}), "\n"]
    out.append(_dump({"targets": config["targets"]}))
    return "".join(out)
