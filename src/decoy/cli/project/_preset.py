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
    scan_prepared_sources,
    scan_refusal_fields,
)
from decoy.cli.exit_codes import EXIT_RUNTIME
from decoy.cli.io import LayoutWarning, shown_path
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
    """`config` with the columns of `source`, or None when the preset keeps its own; and why it
    does, for the user.

    A Parquet file names its columns. A CSV or TSV is read only when the user says that row 1
    holds the names: a file without a header must not put its first record into the pipeline. A
    column takes the preset's rule of the same name, else `redact`. A file that cannot be read
    is refused before anything is written.
    """
    descriptor = source_descriptor(source.absolute())
    if descriptor is None:
        return None, ()
    is_csv = descriptor["format"] == "csv"
    if is_csv and not has_header:
        return None, (_kept(suspect=False),)
    # A source that is not there keeps the preset, as it always did; a declared header is read.
    if not is_csv and not source.is_file():
        return None, ()
    names = _column_names(state, descriptor)
    if names is None:
        return None, (_kept(suspect=True),)
    table = config["tables"][0]
    rules = {column["name"]: column for column in table["columns"]}
    table["columns"] = [_rule_for(name, rules, names) for name in names]
    name = table["name"]
    written = config["sources"][name]["path"]
    config["sources"][name] = {**descriptor, "path": written}
    config["targets"][name]["format"] = descriptor["format"]
    if not _mask_secret_guidance.config_is_keyed(config):
        config["global_settings"].pop("mask_secret_ref", None)
    return config, ()


def extra_sources(sources: Sequence[Path]) -> tuple[LayoutWarning, ...]:
    """A preset writes one table, so every file after the first is named as not used."""
    text = "the preset writes one table: {} is not used."
    return tuple(
        LayoutWarning(EXTRA_SOURCE_IGNORED, text.format(shown_path(path))) for path in sources[1:]
    )


def _kept(*, suspect: bool) -> LayoutWarning:
    text = _init_text.preset_columns_kept(suspect=suspect)
    return LayoutWarning(PRESET_COLUMNS_KEPT, render(text))


def _column_names(state: OutputState, descriptor: dict[str, Any]) -> list[str] | None:
    """The column names as a scan reads them, or None when the scan took row 1 for data and put
    positions in place of the names. Refuses a file that the scan cannot read."""
    from decoy_engine.reasons.warning import SCAN_HEADER_SUSPECT

    from decoy.cli.scanning import scan_descriptors, scan_failure

    refusal = None
    try:
        prepared = scan_prepared_sources(
            {"sources": {"data": descriptor}}, base_dir=Path(descriptor["path"]).parent
        )
    except scan_gate_refusals() as exc:
        refusal = scan_refusal_fields(exc)
    if refusal is not None:
        refuse(state, "init", refusal[0], code=refusal[1])
    with _Contained() as scanning:
        run = scan_descriptors(prepared, rows=1, strategy="head", integrity=False)
    if scanning.error is not None:
        message, code = scan_failure(scanning.error)
        refuse(state, "init", message, code=code, exit_code=EXIT_RUNTIME)
    table = run.core["tables"][0]
    if any(warning["code"] == str(SCAN_HEADER_SUSPECT) for warning in table["warnings"]):
        return None
    return [field["name"] for field in table["fields"]]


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
