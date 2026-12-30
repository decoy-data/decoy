"""The edits `decoy init` makes to a preset for the user's file: its two paths and its columns."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from decoy.cli._sources import csv_file_source, parquet_schema, read_csv_frame
from decoy.cli.project import SOURCE_SUFFIXES, PresetTemplateError, init_text, yaml_quote
from decoy.ui.output import OutputMode, OutputState
from decoy.ui.theme import warn

# A plain-scalar value and an optional trailing comment; quoted values are replaced whole.
_PLAIN_VALUE_WITH_COMMENT = re.compile(r"(?P<value>[^'\"#][^#]*?)(?P<comment>[ \t]+#.*)?\Z")
_KEPT_MESSAGE = (
    "the columns are the preset's, not your file's: row 1 of the CSV names none of them. "
    "Pass --has-header to take the columns from your file."
)


def entry_path_line(lines: list[str], key: str) -> int:
    """Index of the `path:` key directly under the first entry of the top-level `key:` block.

    A deeper `path:` (inside a nested mapping) and the next entry's `path:` are not it.
    """
    head = next((i for i, line in enumerate(lines) if line.rstrip() == f"{key}:"), None)
    entry_indent = child_indent = None
    for i in range(len(lines) if head is None else head + 1, len(lines)):
        text = lines[i].rstrip("\n")
        stripped = text.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(text) - len(stripped)
        if indent == 0 or (entry_indent is not None and indent <= entry_indent):
            break
        if entry_indent is None:
            entry_indent = indent
            continue
        if child_indent is None:
            child_indent = indent
        if indent == child_indent and stripped.startswith("path:"):
            return i
    raise PresetTemplateError(init_text.template_has_no_path(key))


def replace_yaml_path(body: str, key: str, new_path: str) -> str:
    """Rewrite the path of the first entry under the top-level `key:` block.

    Avoids a YAML round-tripper for two paths. A trailing comment on a plain value is
    kept. A template whose shape no longer matches raises instead of silently keeping
    its own path.
    """
    lines = body.splitlines(keepends=True)
    i = entry_path_line(lines, key)
    prefix, rest = lines[i].split("path:", 1)
    ending = "\n" if rest.endswith("\n") else ""
    rest = rest.rstrip("\n").strip()
    match = _PLAIN_VALUE_WITH_COMMENT.match(rest)
    comment = (match.group("comment") or "") if match else ""
    lines[i] = f"{prefix}path: {yaml_quote(new_path)}{comment}{ending}"
    return "".join(lines)


def columns_from_file(
    pathed: bool, config: dict[str, Any], source: Path | None, has_header: bool | None
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """`config` with the columns of `source`, or None when the preset stays as it is; and the
    `--json` warnings.

    A column takes the preset's rule of the same name, else `redact`. Row 1 of a CSV is read as
    names only when the user says so, or when it names a column of the preset: a file without a
    header must not put its first record into the pipeline.
    """
    if not pathed or source is None or not source.is_file():
        return None, {}
    table = config["tables"][0]
    rules = {column["name"]: column for column in table["columns"]}
    found = _file_names(source)
    if found is None:
        return None, {}
    names, descriptor = found
    if descriptor["format"] == "csv" and not has_header and rules.keys().isdisjoint(names):
        return None, {"warnings": [{"code": "init_preset_columns_kept", "message": _KEPT_MESSAGE}]}
    delimiter = descriptor.get("delimiter")
    if set(names) == set(rules) and descriptor["format"] == "csv" and delimiter is None:
        return None, {}
    table["columns"] = [_rule_for(name, rules, names) for name in names]
    name = table["name"]
    written = config["sources"][name]["path"]
    config["sources"][name] = {**descriptor, "path": written}
    config["targets"][name]["format"] = descriptor["format"]
    return config, {}


def say_kept(state: OutputState, warnings: dict[str, Any]) -> None:
    """The warnings of `columns_from_file` on stderr, for a person."""
    if state.mode is OutputMode.default:
        for record in warnings.get("warnings", []):
            state.err_console.print(warn("warning:"), record["message"], markup=False)


def _file_names(source: Path) -> tuple[list[str], dict[str, Any]] | None:
    """The column names of `source` as a run reads them, and its source descriptor. None when the
    suffix is unknown or the file cannot be read: `validate` then says why."""
    kind = SOURCE_SUFFIXES.get(source.suffix.lower())
    if kind is None:
        return None
    file_format, delimiter = kind
    path = source.absolute()
    try:
        if file_format == "parquet":
            entry = {"type": "file", "format": "parquet", "path": str(path)}
            return list(parquet_schema(path).names), entry
        entry = csv_file_source(path, **({"delimiter": delimiter} if delimiter else {}))
        frame = read_csv_frame("data", entry, path.parent, dtype=str, nrows=0)
    except Exception:
        return None
    return [str(column) for column in frame.columns], entry


def _rule_for(name: str, rules: dict[str, dict[str, Any]], names: list[str]) -> dict[str, Any]:
    rule = rules.get(name)
    if rule is None:
        return {"name": name, "strategy": "redact"}
    options = rule.get("provider_config", {})
    if options.get("group_by") not in (None, *names):  # the file has no such column
        kept = {key: value for key, value in options.items() if key != "group_by"}
        return {**rule, "provider_config": kept}
    return rule
