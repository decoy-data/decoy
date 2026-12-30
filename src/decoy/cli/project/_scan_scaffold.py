"""The scan path of `decoy init SOURCES...`: one scan, one starter config, one scaffold text.

Flow: refuse a URL source, refuse an output that is an input, a link or already exists, resolve the
sources (the header flag is required, as on `decoy scan`), scan once through `scan_descriptors`,
build the config with the engine's `starter_config`, rewrite each source path to be relative to
the scaffold, render as `.decoy` (the default) or YAML, and check the text parses. Nothing is
written here; `cli/init.py` owns the write.

Every refusal is fixed text, a file name the user typed, or an engine reason code. No cell value
is read into a message: the starter names columns from the profile, so a scan that flags
`scan_header_suspect` is refused before any column name is printed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, NoReturn

import typer

from decoy import _mask_secret_guidance
from decoy._safe_messages import render, text_of
from decoy.cli._sources import scan_gate_refusals, scan_prepared_sources, scan_refusal_fields
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.io import is_uri
from decoy.cli.project import _init_text
from decoy.cli.project._columns import (
    UnsafeNameError,
    check_names,
    check_text,
    comment_text,
    render_scaffold,
)
from decoy.cli.project._init_errors import (
    HEADER_SUSPECT_CODE,
    OUTPUT_EXISTS,
    REMOTE_SOURCE,
    SCAN_FLAG_WITHOUT_SOURCE,
    SOURCE_EMPTY,
    ScaffoldError,
)
from decoy.cli.project._init_text import ScanFlag
from decoy.cli.project._init_writes import confirm_overwrites, guard_init_outputs
from decoy.cli.project._scaffold import (
    Placement,
    ScaffoldKind,
    placed_members,
    source_text,
    target_text,
)
from decoy.cli.project._scan_notes import (
    NoteRecord,
    json_notes,
    legend_block,
    legend_lines,
    note_records,
    review_map,
    schema_fit_count,
    withheld_count,
)
from decoy.cli.scanning import (
    DEFAULT_SCAN_ROWS,
    DetectorsUsageError,
    ScanUsageError,
    check_scan_options,
    detector_members,
    detectors_line,
    is_fixed_width_path,
    preflight,
    require_header_row,
    resolve_pre_scan,
    resolve_sources,
    scan_descriptors,
    scan_failure,
    warn_separators,
)
from decoy.cli.usage import NameOrFilesRefusal, OneFitFileRefusal
from decoy.operands import TABLE_NAME_REFUSED, operand_refused, operand_text
from decoy.safe_url import Locator
from decoy.ui.output import OutputMode, OutputState, emit_error, emit_json
from decoy.ui.theme import code as code_style
from decoy.ui.theme import hint, success

if TYPE_CHECKING:
    from decoy_engine.profiling import ScanSet, StarterConfig

    from decoy._safe_messages import SafeText

# Builds the `.decoy` text: `decoy.cli.lang.decoy_scaffold`, handed in by `cli/init.py` so this
# module (which `decoy run` reaches) does not import the language commands.
DecoyText = Callable[..., str]


@dataclass(frozen=True)
class ScanOptions:
    """The scan flags `decoy init` shares with `decoy scan`."""

    has_header: bool | None
    column_names: str | None
    fmt: str | None
    layout: Path | None
    rows: int | None
    detectors: str | None
    ner_model: str | None

    def given_flags(self) -> list[ScanFlag]:
        """The scan flags the user typed, in a fixed order; empty when none."""
        flags = {
            ScanFlag.HEADER: self.has_header,
            ScanFlag.COLUMN_NAMES: self.column_names,
            ScanFlag.FORMAT: self.fmt,
            ScanFlag.LAYOUT: self.layout,
            ScanFlag.ROWS: self.rows,
            ScanFlag.DETECTORS: self.detectors,
            ScanFlag.NER_MODEL: self.ner_model,
        }
        return [flag for flag, value in flags.items() if value is not None]


@dataclass(frozen=True)
class Scaffold:
    """The scaffold text and the counts `--json` reports."""

    body: str
    table_count: int
    column_count: int
    suggestion_counts: dict[str, int]
    review_count: int
    detectors: list[dict[str, Any]]
    kind: ScaffoldKind = "yaml"
    keyed: bool = False  # the config needs a mask secret; set for every kind
    link_candidate_count: int = 0  # shared key groups, not columns
    notes: list[dict[str, Any]] = field(default_factory=list)  # the `--json` `notes` member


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
    message: SafeText,
    *,
    code: str | None = None,
    hint: SafeText | None = None,
    exit_code: int = EXIT_INPUT,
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
        refuse(state, _init_text.remote_source(), code=REMOTE_SOURCE)
    try:
        check_text(*given)
    except UnsafeNameError as exc:
        refuse(state, text_of(exc), code=exc.code)


def refuse_unusable_sources(state: OutputState, files: Iterable[str | None]) -> None:
    """Exit 1 when a data file operand fails the table-identity rule (a credential in its name).

    Runs on every classified source (`--source`, the positional file, every file of a multi-file
    scan) before placement derives a member name or a path from it. Nothing is rewritten or shown."""
    if any(f is not None and operand_refused(Path(f)) for f in files):
        refuse(state, operand_text(), code=TABLE_NAME_REFUSED)


def check_destination(
    state: OutputState, destination: Placement, inputs: Sequence[Path], *, yes: bool
) -> frozenset[Path]:
    """Refuse an unsafe output (the init guard) or one that exists without `--yes`.

    An early, cheap refusal before the scan; the writer runs the same guard again. Returns the
    outputs whose overwrite is confirmed, for the writer.
    """
    out = destination.yaml
    if out is None:
        return frozenset()
    guard_init_outputs(state, [out], inputs)

    def refuse_existing() -> NoReturn:
        refuse(
            state,
            _init_text.output_exists(),
            code=OUTPUT_EXISTS,
            hint=_init_text.output_exists_hint(),
        )

    return confirm_overwrites(state, [out], yes=yes, refuse_existing=refuse_existing, prompt=False)


def report_scaffold(
    state: OutputState,
    scaffold: Scaffold,
    destination: Placement,
    sources: Sequence[Path],
    *,
    out: Path,
    next_ref: str,
    shown: str,
) -> bool:
    """Print the `--json` envelope or the human summary. True when it printed the human one."""
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "init",
                "status": "ok",
                "out": str(out),
                "mode": "scaffold-from-sources",
                "sources": [str(Locator(str(s))) for s in sources],
                "table_count": scaffold.table_count,
                "column_count": scaffold.column_count,
                "suggestion_counts": scaffold.suggestion_counts,
                "review_count": scaffold.review_count,
                "notes": scaffold.notes,
                "link_candidate_count": scaffold.link_candidate_count,
                "detectors": scaffold.detectors,
                **placed_members(destination),
            },
        )
        return False
    if state.mode is OutputMode.quiet:
        return False
    state.console.print()
    state.console.print(
        success("OK"),
        "scaffolded",
        code_style(shown),
        "from",
        code_style(", ".join(str(Locator(str(s))) for s in sources)),
    )
    if scaffold.link_candidate_count > 0:
        state.console.print(
            f"{scaffold.link_candidate_count} shared key group(s) "
            f"({scaffold.suggestion_counts['shared_key']} columns) set to hash, "
            "one namespace per group. Check the note beside each suggested key."
        )
    if changed := schema_fit_count(scaffold.notes):
        line = _init_text.columns_may_not_fit(changed, scaffold.column_count)
        state.console.print(render(line))
    if withheld := withheld_count(scaffold.notes):
        state.console.print(render(_init_text.notes_withheld(withheld)))
    if scaffold.kind == "decoy":
        state.console.print(
            hint("Next:"),
            "check each line marked with ?, remove the ? before the note when it is right, then",
            code_style(_mask_secret_guidance.validate_command(next_ref)),
            soft_wrap=True,
        )
        return True
    state.console.print(
        hint("Next:"),
        "check the note beside each column, edit as needed, then",
        code_style(_mask_secret_guidance.validate_command(next_ref)),
        soft_wrap=True,
    )
    return True


def classify_tokens(
    state: OutputState, given: Sequence[str], source: str | None, preset: str | None, o: ScanOptions
) -> bool:
    """True when the positional tokens are data files to scan, never a pipeline name.

    One rule: a scan flag or a fixed-width suffix says "scan". With nothing to scan a scan flag
    is refused, before placement can prompt or write.
    """
    if source is not None and not source.strip():  # an unset shell variable is not "absent"
        refuse(state, _init_text.source_empty(), code=SOURCE_EMPTY)
    flags = o.given_flags()
    # A scan flag beside `--preset` never gets here: the flag table refuses it from argv.
    if flags and source is None and not given:
        refuse(state, _init_text.flags_without_source(flags), code=SCAN_FLAG_WITHOUT_SOURCE)
    suffix = any(is_fixed_width_path(Path(t)) for t in given)
    return preset is None and source is None and bool(given) and bool(flags or suffix)


def check_token_count(given: Sequence[str], source: str | None, preset: str | None) -> None:
    """Several tokens must all be data files, and `--preset generate` fits one: usage errors."""
    if len(given) < 2:
        return
    if source is not None or not all(Path(t).is_file() for t in given):
        raise NameOrFilesRefusal()
    if preset == "generate":
        raise OneFitFileRefusal()


def file_to_fit(
    state: OutputState, preset: str | None, source: Path | None, o: ScanOptions
) -> Path | None:
    """The CSV `--preset generate` fits, its header declared; None: no file, so no flags."""
    if preset != "generate" and (preset is None or source is not None):
        return None
    if source is None:
        flags = o.given_flags()
        if flags:
            refuse(state, _init_text.flags_without_source(flags), code=SCAN_FLAG_WITHOUT_SOURCE)
        return None
    require_header_row(state, "init", o.has_header)
    return source


def _target(descriptor: dict[str, Any], shown: Locator) -> dict[str, Any]:
    """A bare target named from the source; a Parquet source gets Parquet, anything else CSV."""
    file_format = "parquet" if descriptor["format"] == "parquet" else "csv"
    return {"type": "file", "format": file_format, "path": target_text(shown.path, file_format)}


def _header(
    shown: Sequence[Locator],
    detectors: str,
    config: dict[str, Any],
    filename: str,
    legend: tuple[str, ...],
) -> str:
    from decoy_engine.secret_providers import keyed_columns_for_config

    names = [p.path.name for p in shown]
    check_text(detectors)  # engine ids and versions; a pack file could hold anything

    lines = [
        "# Decoy pipeline scaffold (scan-driven).",
        comment_text("Generated by `decoy init` from {files}.", files=", ".join(names)),
        f"# Detectors that ran: {detectors}.",
        *legend_block("# The note beside each column says why the scan chose it:", legend),
        "# When you are satisfied with the choices, run "
        f"`{_mask_secret_guidance.validate_command(filename)}`.",
        "#",
        "# Run `decoy explain pipeline` for the V2 pipeline shape.",
    ]
    text = "\n".join(lines) + "\n"
    keyed = keyed_columns_for_config(config)
    if not keyed:
        text += f"# Then run `{_mask_secret_guidance.run_command(filename)}`.\n"
    if keyed:
        keyed_names = ", ".join(f"{k.table}.{k.column}" for k in keyed)
        text += "#\n" + _mask_secret_guidance.yaml_comment(filename)
        text += comment_text("Keyed columns: {names}.", names=keyed_names) + "\n"
    return text


def _decoy_header(
    shown: Sequence[Locator],
    detectors: str,
    config: dict[str, Any],
    filename: str,
    legend: tuple[str, ...],
) -> list[str]:
    """The comment lines above a `.decoy` scaffold. Every name goes through `comment_text`."""
    from decoy_engine.secret_providers import keyed_columns_for_config

    names = [p.path.name for p in shown]
    check_text(detectors)  # engine ids and versions; a pack file could hold anything
    lines = [
        "# Decoy pipeline scaffold (scan-driven).",
        comment_text("Written by `decoy init` from a scan of {files}.", files=", ".join(names)),
        f"# Detectors that ran: {detectors}.",
        "# Each line marked with ? was suggested by the scan. Check it, then remove the ? "
        "before the note.",
        *legend_block("# The note at the end of a line says why the scan chose it:", legend),
        "# `decoy validate` lists the lines that are still marked.",
        "#",
        "# Run `decoy explain pipeline` for the V2 pipeline shape.",
    ]
    keyed = keyed_columns_for_config(config)
    if keyed:
        keyed_names = ", ".join(f"{k.table}.{k.column}" for k in keyed)
        lines.append("#")
        lines += _mask_secret_guidance.decoy_comment(filename).splitlines()
        lines.append(comment_text("Keyed columns: {names}.", names=keyed_names))
    return lines


def build_scaffold(
    state: OutputState,
    sources: Sequence[Path],
    destination: Placement,
    options: ScanOptions,
    kind: ScaffoldKind = "yaml",
    decoy_text: DecoyText | None = None,
) -> Scaffold:
    """Scan `sources` once and return the scaffold text, as `kind`. Exits through `typer.Exit`
    on a refusal."""
    gate_refusal: tuple[SafeText, str | None] | None = None
    rows = DEFAULT_SCAN_ROWS if options.rows is None else options.rows
    try:
        descriptors, shown = resolve_sources(
            sources,
            fmt=options.fmt,
            layout=options.layout,
            has_header=options.has_header,
            column_names=options.column_names,
        )
        pre_scan = resolve_pre_scan(options.detectors, options.ner_model)
        check_scan_options(rows, "head")
        prepared = scan_prepared_sources({"sources": descriptors}, base_dir=Path.cwd())
    except (ScanUsageError, DetectorsUsageError) as exc:
        refuse(
            state,
            text_of(exc),
            hint=getattr(exc, "hint_text", None),
            code=getattr(exc, "code", None),
        )
    except scan_gate_refusals() as exc:
        gate_refusal = scan_refusal_fields(exc)
    if gate_refusal is not None:
        refuse(state, gate_refusal[0], code=gate_refusal[1])
    preflight(state, pre_scan, command="init")

    with _Contained() as scanning:
        run = scan_descriptors(prepared, rows=rows, strategy="head", pre_scan=pre_scan)
    if scanning.error is not None:
        message, code = scan_failure(scanning.error)
        refuse(state, message, code=code, exit_code=EXIT_RUNTIME)

    starter, problem = _starter(run.result, descriptors, shown)
    if problem is not None:
        refuse(state, problem[0], code=problem[1], exit_code=problem[2])
    assert starter is not None
    config = starter.config
    if _mask_secret_guidance.config_is_keyed(config):
        # One place for both formats: the reference is on the config before either is rendered,
        # so exporting the variable is all a run needs.
        config.setdefault("global_settings", {})["mask_secret_ref"] = (
            _mask_secret_guidance.SECRET_REF
        )
    for name, entry in config["sources"].items():
        entry["path"] = source_text(shown[name].path, destination)
    warn_separators(state, run.core)
    members = detector_members(run.core)
    detectors = detectors_line(members)
    body, records = _render_or_refuse(
        state,
        kind,
        config,
        starter,
        list(shown.values()),
        detectors,
        decoy_text,
        _scaffold_filename(destination, kind),
    )
    _check_config(state, config)
    columns = sum(len(t["columns"]) for t in config["tables"])
    from decoy_engine.profiling import DECIDED_BY  # the engine owns the `decided_by` vocabulary

    counts = dict.fromkeys(DECIDED_BY, 0)
    for suggestion in starter.suggestions:
        counts[suggestion.decided_by] += 1
    keyed = _mask_secret_guidance.config_is_keyed(config)
    return Scaffold(
        body,
        len(config["tables"]),
        columns,
        counts,
        len(records),
        members,
        kind,
        keyed,
        link_candidate_count=len(starter.shared_keys),
        notes=json_notes(records),
    )


def _scaffold_filename(destination: Placement, kind: ScaffoldKind) -> str:
    """The name the user will run: the chosen `-o` or member path, else the kind's default."""
    if destination.yaml is not None:
        return str(destination.yaml)
    return f"pipeline.{kind}"


def _render_or_refuse(
    state: OutputState,
    kind: ScaffoldKind,
    config: dict[str, Any],
    starter: StarterConfig,
    shown: Sequence[Locator],
    detectors: str,
    decoy_text: DecoyText | None,
    filename: str,
) -> tuple[str, list[NoteRecord]]:
    """The scaffold text of `kind` and its note records, or a refusal that exits.

    A control character in a name or note is exit 1 for both kinds. A `.decoy` scaffold that
    cannot be written, fails its mark-count check, or lacks a short note is exit 3 with fixed text.
    """
    unsafe: UnsafeNameError | None = None
    failed: ScaffoldError | None = None
    body = ""
    records: list[NoteRecord] = []
    try:
        records = note_records(starter)
        notes = review_map(records)
        legend = legend_lines(records)
        if kind == "decoy":
            assert decoy_text is not None, "a .decoy scaffold needs decoy_text"
            check_names(config)
            check_text(*notes.values())
            body = decoy_text(
                config, notes, header=_decoy_header(shown, detectors, config, filename, legend)
            )
        else:
            body = render_scaffold(
                config, notes, header=_header(shown, detectors, config, filename, legend)
            )
    except UnsafeNameError as exc:
        unsafe = exc
    except ScaffoldError as exc:
        failed = exc
    if unsafe is not None:
        refuse(state, text_of(unsafe), code=unsafe.code)
    if failed is not None:
        refuse(state, text_of(failed), exit_code=EXIT_RUNTIME)
    return body, records


def _starter(
    result: ScanSet, descriptors: dict[str, dict[str, Any]], shown: dict[str, Locator]
) -> tuple[StarterConfig | None, tuple[SafeText, str | None, int] | None]:
    """`starter_config` for the scan, or a `(message, code, exit)` refusal. Never the exception."""
    from decoy_engine import reasons
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.profiling import starter_config

    targets = {name: _target(descriptors[name], shown[name]) for name in descriptors}
    problem: tuple[SafeText, str | None, int] | None = None
    built = None
    with _Contained() as starting:
        try:
            built = starter_config(result, targets=targets)
        except PipelineConfigError as exc:
            codes = {str(p.code) for p in exc.problems}
            if str(reasons.config.STARTER_HEADER_SUSPECT) in codes:
                problem = (_init_text.header_suspect(), HEADER_SUSPECT_CODE, EXIT_INPUT)
            else:
                message, code = scan_refusal_fields(exc)
                problem = (message, code, EXIT_INPUT)
    if starting.error is not None:
        problem = (_init_text.starter_failed(starting.error), None, EXIT_RUNTIME)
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
        refuse(state, _init_text.scaffold_invalid(checking.error), exit_code=EXIT_RUNTIME)


__all__ = [
    "Scaffold",
    "ScanOptions",
    "build_scaffold",
    "check_destination",
    "classify_tokens",
    "refuse",
    "refuse_unusable_names",
    "report_scaffold",
]
