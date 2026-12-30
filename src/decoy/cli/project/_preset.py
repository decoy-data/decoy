"""A preset rewritten for the user's file: its columns, its header comment and its text."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from decoy import _mask_secret_guidance
from decoy._safe_messages import text_of
from decoy.cli._sources import (
    csv_file_source,
    parquet_schema,
    read_csv_frame,
    scan_prepared_sources,
)
from decoy.cli.exit_codes import EXIT_RUNTIME
from decoy.cli.project._columns import UnsafeNameError, render_scaffold
from decoy.cli.project._common import refuse
from decoy.cli.project._init_errors import ScaffoldError
from decoy.cli.project._scaffold import SOURCE_SUFFIXES
from decoy.ui.output import OutputMode, OutputState
from decoy.ui.theme import warn

_KEPT_MESSAGE = (
    "the columns are the preset's, not your file's: row 1 of the CSV names none of them. "
    "Pass --has-header to take the columns from your file."
)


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
    plain_csv = descriptor["format"] == "csv" and "delimiter" not in descriptor
    if plain_csv and set(names) == set(rules):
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


def own_yaml(
    state: OutputState,
    preset: str,
    config: dict[str, Any],
    keyed: bool,
    filename: str,
    what: str,
) -> str:
    """The YAML of a preset whose columns are the file's. A name that cannot be written is
    refused with the scaffold's fixed text."""
    header = "".join(f"{line}\n" for line in _header(preset, keyed, filename, what))
    unsafe: UnsafeNameError | None = None
    text = ""
    try:
        text = render_scaffold(config, {}, header=header)
    except UnsafeNameError as exc:
        unsafe = exc
    if unsafe is not None:
        refuse(state, "init", text_of(unsafe), code=unsafe.code)
    return text


def own_decoy(
    state: OutputState,
    preset: str,
    config: dict[str, Any],
    keyed: bool,
    filename: str,
    what: str,
    render: Callable[..., str],
) -> str:
    """`.decoy` text for a rewritten preset, or a fixed-text exit 3 when it cannot be written."""
    header = _header(preset, keyed, filename, what)
    failed: ScaffoldError | None = None
    text = ""
    try:
        text = render(config, {}, header=header)
    except ScaffoldError as exc:
        failed = exc
    if failed is not None:
        refuse(state, "init", text_of(failed), exit_code=EXIT_RUNTIME)
    return text


def _header(preset: str, keyed: bool, filename: str, what: str) -> list[str]:
    header = [
        f"# Decoy pipeline from the {preset} preset, {what}.",
        "# Written by `decoy init`. The preset's own comments are not kept here:",
        f"# `{_mask_secret_guidance.show_template_command(preset)}` prints the full text.",
    ]
    if keyed:
        header += ["#", *_mask_secret_guidance.decoy_comment(filename).splitlines()]
    return header


def _file_names(source: Path) -> tuple[Sequence[str], dict[str, Any]] | None:
    """The column names of `source` as a run reads them, and its source descriptor. None when the
    suffix is unknown or the file cannot be read: `validate` then says why."""
    from decoy_engine import DecoyError

    kind = SOURCE_SUFFIXES.get(source.suffix.lower())
    if kind is None:
        return None
    file_format, delimiter = kind
    path = source.absolute()
    entry: dict[str, Any] = {"type": "file", "format": "parquet", "path": str(path)}
    if file_format == "csv":
        entry = csv_file_source(path, **({"delimiter": delimiter} if delimiter else {}))
    try:
        scan_prepared_sources({"sources": {"data": entry}}, base_dir=path.parent)
        if file_format == "parquet":
            return list(parquet_schema(path).names), entry
        frame = read_csv_frame("data", entry, path.parent, dtype=str, nrows=0)
    except (OSError, ValueError, DecoyError):
        return None
    return [str(column) for column in frame.columns], entry


def _rule_for(name: str, rules: dict[str, dict[str, Any]], names: Sequence[str]) -> dict[str, Any]:
    rule = rules.get(name)
    if rule is None:
        return {"name": name, "strategy": "redact"}
    options = rule.get("provider_config", {})
    if options.get("group_by") not in (None, *names):  # the file has no such column
        kept = {key: value for key, value in options.items() if key != "group_by"}
        return {**rule, "provider_config": kept}
    return rule
