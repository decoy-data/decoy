"""A preset rewritten for the user's file: its columns, its header comment and its text."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from decoy import _mask_secret_guidance
from decoy._safe_messages import render, text_of
from decoy.cli._sources import (
    csv_file_source,
    scan_gate_refusals,
    scan_refusal_fields,
)
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.gate import source_file_refusal
from decoy.cli.io import LayoutWarning
from decoy.cli.project import _init_text
from decoy.cli.project._columns import UnsafeNameError, render_scaffold
from decoy.cli.project._common import refuse
from decoy.cli.project._init_errors import (
    EXTRA_SOURCE_IGNORED,
    PRESET_COLUMNS_KEPT,
    ScaffoldError,
)
from decoy.cli.project._scaffold import SOURCE_SUFFIXES
from decoy.cli.project._scan_scaffold import _Contained
from decoy.ui.output import OutputState


def source_descriptor(path: Path) -> dict[str, Any] | None:
    """The source descriptor `init` declares for `path`, from its suffix, or None when the suffix
    is unknown: `.parquet` and `.pq` are parquet, `.tsv` is csv with a tab delimiter."""
    kind = SOURCE_SUFFIXES.get(path.suffix.lower())
    if kind is None:
        return None
    file_format, delimiter = kind
    if file_format == "parquet":
        return {"type": "file", "format": "parquet", "path": str(path)}
    return csv_file_source(str(path), **({"delimiter": delimiter} if delimiter else {}))


def columns_from_file(
    state: OutputState, config: dict[str, Any], source: Path, has_header: bool | None
) -> tuple[dict[str, Any] | None, tuple[LayoutWarning, ...]]:
    """`config` for the file `source`, or None when the preset stays as it is; and why its
    columns are kept, for the user.

    A Parquet file names its columns. A CSV or TSV is read only when the user says that row 1
    holds the names: a file without a header must not put its first record into the pipeline. A
    column takes the preset's rule of the same name, else `redact`. Where the preset keeps its
    columns, the source still gets the file's dialect. A CSV declared with a header that cannot
    be read is refused before anything is written.
    """
    descriptor = source_descriptor(source.absolute())
    if descriptor is None:
        return None, ()
    if descriptor["format"] == "csv" and not has_header:
        return _kept(config, descriptor, "flag")
    names, suspect = _read_names(state, descriptor)
    if names is None:
        return _kept(config, descriptor, "unreadable")
    if suspect:
        return _kept(config, descriptor, "suspect")
    table = config["tables"][0]
    rules = {column["name"]: column for column in table["columns"]}
    table["columns"] = [_rule_for(name, rules, names) for name in names]
    _declare(config, descriptor)
    if not _mask_secret_guidance.config_is_keyed(config):
        config["global_settings"].pop("mask_secret_ref", None)
    return config, ()


def _declare(config: dict[str, Any], descriptor: dict[str, Any]) -> None:
    """Give the preset's one source and target the dialect of `descriptor`, keeping the path."""
    name = config["tables"][0]["name"]
    written = config["sources"][name]["path"]
    config["sources"][name] = {**descriptor, "path": written}
    config["targets"][name]["format"] = descriptor["format"]


def _kept(
    config: dict[str, Any], descriptor: dict[str, Any], why: str
) -> tuple[dict[str, Any] | None, tuple[LayoutWarning, ...]]:
    text = _init_text.preset_columns_kept(why)
    warnings = (LayoutWarning(PRESET_COLUMNS_KEPT, render(text)),)
    if descriptor["format"] == "csv" and "delimiter" not in descriptor:
        return None, warnings  # the preset already declares this dialect
    _declare(config, descriptor)
    return config, warnings


def extra_sources(sources: Sequence[Path]) -> tuple[LayoutWarning, ...]:
    """A preset writes one table, so every file after the first is named as not used."""
    return tuple(
        LayoutWarning(EXTRA_SOURCE_IGNORED, render(_init_text.extra_source_ignored(path, position)))
        for position, path in enumerate(sources[1:], start=2)
    )


def _read_names(state: OutputState, descriptor: dict[str, Any]) -> tuple[list[str] | None, bool]:
    """`scan_first_row` for `init`. A CSV that cannot be read is refused, and so is a file whose
    column name holds a password. Another Parquet file that cannot be read gives (None, False):
    the preset is then written, as it was before."""
    from decoy_engine.reasons.config import NAME_HOLDS_PASSWORD

    from decoy.cli import scanning

    refusal: tuple[Any, ...] | None = None
    found: tuple[list[str], bool] | None = None
    with _Contained() as reading:
        try:
            found = scanning.scan_first_row(descriptor)
        except scan_gate_refusals() as exc:
            line = source_file_refusal(exc)
            said = scan_refusal_fields(exc) if line is None else (line, getattr(exc, "code", None))
            refusal = (*said, EXIT_INPUT)
    if reading.error is not None:
        refusal = scanning.scan_failure(reading.error)
    if found is not None:
        return found
    if refusal is not None and (
        descriptor["format"] == "csv" or refusal[1] == str(NAME_HOLDS_PASSWORD)
    ):
        refuse(state, "init", refusal[0], code=refusal[1], exit_code=refusal[2])
    return None, False


def _rule_for(name: str, rules: dict[str, dict[str, Any]], names: Sequence[str]) -> dict[str, Any]:
    rule = rules.get(name)
    if rule is None:
        return {"name": name, "strategy": "redact"}
    options = rule.get("provider_config", {})
    if options.get("group_by") not in (None, *names):  # the file has no such column
        kept = {key: value for key, value in options.items() if key != "group_by"}
        return {**rule, "provider_config": kept}
    return rule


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
    comment = _mask_secret_guidance.yaml_comment(filename) if keyed else ""
    header = "".join(f"{line}\n" for line in _header(preset, comment, what))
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
    write: Callable[..., str],
) -> str:
    """`.decoy` text for a rewritten preset, or a fixed-text exit 3 when it cannot be written."""
    comment = _mask_secret_guidance.decoy_comment(filename) if keyed else ""
    failed: ScaffoldError | None = None
    text = ""
    try:
        text = write(config, {}, header=_header(preset, comment, what))
    except ScaffoldError as exc:
        failed = exc
    if failed is not None:
        refuse(state, "init", text_of(failed), exit_code=EXIT_RUNTIME)
    return text


def _header(preset: str, keyed_comment: str, what: str) -> list[str]:
    header = [
        f"# Decoy pipeline from the {preset} preset, {what}.",
        "# Written by `decoy init`. The preset's own comments are not kept here:",
        f"# `{_mask_secret_guidance.show_template_command(preset)}` prints the full text.",
    ]
    if keyed_comment:
        header += ["#", *keyed_comment.splitlines()]
    return header
