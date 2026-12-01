"""The scan path of `decoy init SOURCES...`: one scan, one starter config, one scaffold text.

Flow: refuse a URL source, refuse an output that is an input or already exists, resolve the
sources (the header flag is required, as on `decoy scan`), scan once through `scan_descriptors`,
build the config with the engine's `starter_config`, rewrite each source path to be relative to
the scaffold, render, and check the text parses. Nothing is written here; `cli/init.py` owns
the write.

Every refusal is fixed text, a file name the user typed, or an engine reason code. No cell value
is read into a message: the starter names columns from the profile, so a scan that flags
`scan_header_suspect` is refused before any column name is printed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, NoReturn

import typer

from decoy import _mask_secret_guidance
from decoy.cli._sources import scan_gate_refusals, scan_prepared_sources, scan_refusal_fields
from decoy.cli.exit_codes import EXIT_RUNTIME, EXIT_USAGE
from decoy.cli.io import OutputKind, RunOutput, is_uri, resolved_output_collisions
from decoy.cli.project._columns import UnsafeNameError, check_text, comment_text, render_scaffold
from decoy.cli.project._scaffold import Placement, source_text, target_text
from decoy.cli.scanning import (
    DetectorsUsageError,
    ScanUsageError,
    check_scan_options,
    detector_members,
    detectors_line,
    preflight,
    resolve_pre_scan,
    resolve_sources,
    scan_descriptors,
    scan_failure,
)
from decoy.ui.output import OutputState, emit_error

if TYPE_CHECKING:
    from decoy_engine.profiling import ScanSet, StarterConfig

_REMOTE = "decoy init reads local files only; cloud sources are not supported here."
_OUTPUT_IS_INPUT = "The output file is one of the input files; init will not overwrite an input."
_OUTPUT_SYMLINK = "The output file is a symbolic link; give the real path of the file to write."
_OUTPUT_EXISTS = "The output file already exists."
_OUTPUT_EXISTS_HINT = "rerun with --yes to replace it."
HEADER_SUSPECT = (
    "A file looks like it has no header row. For one file, run again with --no-header and "
    "--column-names A,B,... (one name per column)."
)


@dataclass(frozen=True)
class ScanOptions:
    """The scan flags `decoy init` shares with `decoy scan`."""

    has_header: bool | None
    column_names: str | None
    fmt: str | None
    layout: Path | None
    rows: int
    detectors: str | None
    ner_model: str | None


@dataclass(frozen=True)
class Scaffold:
    """The scaffold text and the counts `--json` reports."""

    body: str
    table_count: int
    column_count: int


class _Contained:
    """A boundary that keeps one engine failure out of the traceback and the output.

    The engine can fail in ways nobody listed, and its message and frames can hold a cell. The
    caller reads only the exception's class and reason code, after the block has closed, so the
    exit it raises has no `__context__`. `Exception` only: Ctrl-C and `typer.Exit` pass through.
    """

    error: Exception | None = None

    def __enter__(self) -> _Contained:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if isinstance(value, Exception) and not isinstance(value, typer.Exit):
            self.error = value
            return True
        return False


def refuse(
    state: OutputState,
    message: str,
    *,
    code: str | None = None,
    hint: str | None = None,
    exit_code: int = EXIT_USAGE,
) -> NoReturn:
    """Print a fixed-text refusal and exit. Nothing here is built from a cell value."""
    emit_error(state, "init", message, code=code, hint=hint)
    raise typer.Exit(code=exit_code)


def refuse_unusable_names(state: OutputState, raw: Iterable[str | None]) -> None:
    """Exit 1 for a URL source (`init.remote_source`) or a control character in a name.

    Runs on the raw strings before any `Path`, placement or logging context is built, so a
    credential in a URL never reaches an error. The URL test is the one `is_uri`.
    """
    given = [r for r in raw if r is not None]
    if any(is_uri(r) for r in given):
        refuse(state, _REMOTE, code="init.remote_source")
    try:
        check_text(*given)
    except UnsafeNameError as exc:
        refuse(state, str(exc), code=exc.code)


def refuse_unsafe_output(
    state: OutputState, destination: Placement, inputs: Sequence[Path]
) -> None:
    """Refuse an output that resolves onto an input, or that is a symlink. Runs before any write.

    The collision check is the one `run` uses, with the scaffold registered as a side output, so
    links, hard links and case folding are covered, with or without `--yes`. Stdout has no file.
    A symlinked output is refused because source paths are written relative to the link's folder
    while the write lands in the target's folder.
    """
    out = destination.yaml
    if out is None:
        return
    outputs = (RunOutput("-o", OutputKind.SCAFFOLD, out, replaces_final=False),)
    protected = tuple((f"input {i}", p) for i, p in enumerate(inputs, start=1))
    if resolved_output_collisions(outputs, protected=protected) is not None:
        refuse(state, _OUTPUT_IS_INPUT, code="init.output_is_input")
    if out.is_symlink():
        refuse(state, _OUTPUT_SYMLINK, code="init.output_symlink")


def check_destination(
    state: OutputState, destination: Placement, inputs: Sequence[Path], *, yes: bool
) -> None:
    """Refuse an unsafe output (`refuse_unsafe_output`) or one that exists without `--yes`."""
    out = destination.yaml
    if out is None:
        return
    refuse_unsafe_output(state, destination, inputs)
    if not yes and out.exists():
        refuse(state, _OUTPUT_EXISTS, code="init.output_exists", hint=_OUTPUT_EXISTS_HINT)


def _target(descriptor: dict[str, Any], shown: str) -> dict[str, Any]:
    """A bare target named from the source; a Parquet source gets Parquet, anything else CSV."""
    file_format = "parquet" if descriptor["format"] == "parquet" else "csv"
    return {"type": "file", "format": file_format, "path": target_text(Path(shown), file_format)}


def _header(shown: Sequence[str], detectors: str, config: dict[str, Any]) -> str:
    from decoy_engine import keyed_columns_for_config

    names = [Path(p).name for p in shown]
    check_text(detectors)  # engine ids and versions; a pack file could hold anything

    lines = [
        "# Decoy pipeline scaffold (scan-driven).",
        comment_text("Generated by `decoy init` from {files}.", files=", ".join(names)),
        f"# Detectors that ran: {detectors}.",
        "# Read the # REVIEW: comment above each column before running.",
        "# When you are satisfied with the choices, delete the REVIEW comments",
        "# and run `decoy validate config <this-file>` followed by `decoy run`.",
        "#",
        "# Run `decoy explain pipeline` for the V2 pipeline shape.",
    ]
    text = "\n".join(lines) + "\n"
    keyed = keyed_columns_for_config(config)
    if keyed:
        keyed_names = ", ".join(f"{k.table}.{k.column}" for k in keyed)
        text += "#\n" + _mask_secret_guidance.YAML_COMMENT
        text += comment_text("Keyed columns: {names}.", names=keyed_names) + "\n"
    return text


def build_scaffold(
    state: OutputState, sources: Sequence[Path], destination: Placement, options: ScanOptions
) -> Scaffold:
    """Scan `sources` once and return the scaffold text. Exits through `typer.Exit` on a refusal."""
    gate_refusal: tuple[str, str | None] | None = None
    try:
        descriptors, shown = resolve_sources(
            sources,
            fmt=options.fmt,
            layout=options.layout,
            has_header=options.has_header,
            column_names=options.column_names,
        )
        pre_scan = resolve_pre_scan(options.detectors, options.ner_model)
        check_scan_options(options.rows, "head")
        prepared = scan_prepared_sources({"sources": descriptors}, base_dir=Path.cwd())
    except (ScanUsageError, DetectorsUsageError) as exc:
        refuse(state, str(exc), hint=getattr(exc, "hint_text", None))
    except scan_gate_refusals() as exc:
        gate_refusal = scan_refusal_fields(exc)
    if gate_refusal is not None:
        refuse(state, gate_refusal[0], code=gate_refusal[1])
    preflight(state, {}, pre_scan, command="init")

    with _Contained() as scanning:
        run = scan_descriptors(prepared, rows=options.rows, strategy="head", pre_scan=pre_scan)
    if scanning.error is not None:
        message, code = scan_failure(scanning.error)
        refuse(state, message, code=code, exit_code=EXIT_RUNTIME)

    starter, problem = _starter(run.result, descriptors, shown)
    if problem is not None:
        refuse(state, problem[0], code=problem[1], exit_code=problem[2])
    assert starter is not None
    config = starter.config
    for name, entry in config["sources"].items():
        entry["path"] = source_text(Path(shown[name]), destination)
    detectors = detectors_line(detector_members(run.core))
    unsafe: UnsafeNameError | None = None
    try:
        header = _header(list(shown.values()), detectors, config)
        body = render_scaffold(config, starter.notes, header=header)
    except UnsafeNameError as exc:
        unsafe = exc
    if unsafe is not None:
        refuse(state, str(unsafe), code=unsafe.code)
    _check_config(state, config)
    columns = sum(len(t["columns"]) for t in config["tables"])
    return Scaffold(body, len(config["tables"]), columns)


def _starter(
    result: ScanSet, descriptors: dict[str, dict[str, Any]], shown: dict[str, str]
) -> tuple[StarterConfig | None, tuple[str, str | None, int] | None]:
    """`starter_config` for the scan, or a `(message, code, exit)` refusal. Never the exception."""
    from decoy_engine import reasons
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.profiling import starter_config

    targets = {name: _target(descriptors[name], shown[name]) for name in descriptors}
    problem: tuple[str, str | None, int] | None = None
    built = None
    with _Contained() as starting:
        try:
            built = starter_config(result, targets=targets)
        except PipelineConfigError as exc:
            codes = {str(p.code) for p in exc.problems}
            if str(reasons.config.STARTER_HEADER_SUSPECT) in codes:
                problem = (HEADER_SUSPECT, "init.header_suspect", EXIT_USAGE)
            else:
                message, code = scan_refusal_fields(exc)
                problem = (message, code, EXIT_USAGE)
    if starting.error is not None:
        problem = (
            f"the starter config failed: {type(starting.error).__name__}.",
            None,
            EXIT_RUNTIME,
        )
    return built, problem


def _check_config(state: OutputState, config: dict[str, Any]) -> None:
    """The config, with its rewritten source paths, must still pass the engine's parser.

    The starter validated it before the paths changed. A failure is a bug in this module, not in
    the user's input, so it exits 3. The text is not parsed back: `render_scaffold` is tested to
    load to this config.
    """
    from decoy_engine.config import parse_pipeline_config

    with _Contained() as checking:
        parse_pipeline_config(config)
    if checking.error is not None:
        message = f"the scaffold failed PipelineConfig validation: {type(checking.error).__name__}."
        refuse(state, message, exit_code=EXIT_RUNTIME)


__all__ = [
    "HEADER_SUSPECT",
    "Scaffold",
    "ScanOptions",
    "build_scaffold",
    "check_destination",
    "refuse",
    "refuse_unusable_names",
]
