"""`decoy init` -- interactive scaffolder for a starter pipeline.

The only place wizards belong (CLI_UX_GUIDE.md section 13). Walks the user
through a couple of prompts and writes a starter pipeline they can
iterate on. The body of every preset comes from `decoy.templates`, so
`decoy init --preset hipaa` and `decoy show template hipaa` produce the
same `.decoy` text (YAML with `--yaml` or a `.yaml` output name), up to
input/output path edits.

With data files and no `--preset`, `decoy init` scans them once and writes a starter pipeline
as `.decoy` text (YAML with `--yaml` or a `.yaml` output name). Every rule the scan suggested
ends with `?` and has a short note beside it. The user must check each line and remove its `?`
before running: the scaffold is a best guess, not a binding choice.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import typer
import yaml

from decoy import _mask_secret_guidance, operands
from decoy._atomic import ATOMIC_TARGET_EXISTS, AtomicWriteError
from decoy._atomic_batch import LocalTarget
from decoy._safe_messages import text_of
from decoy.cli.completers import init_presets
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.io import LayoutWarning, explicit_project, run_reference, shown_path
from decoy.cli.lang import decoy_scaffold
from decoy.cli.project import (
    OUTPUT_EXISTS,
    Placement,
    PresetTemplateError,
    ScaffoldKind,
    ScanOptions,
    UnsupportedSourceError,
    build_scaffold,
    check_destination,
    check_token_count,
    classify_tokens,
    columns_from_file,
    confirm_overwrites,
    extra_sources,
    file_to_fit,
    guard_init_outputs,
    init_text,
    own_decoy,
    own_yaml,
    placed_members,
    prepare,
    print_warnings,
    protected_inputs,
    publish_init_files,
    refuse,
    refuse_unusable_names,
    refuse_unusable_sources,
    report_scaffold,
    resolve_destination,
    scaffold_kind,
    source_descriptor,
    source_text,
    target_text,
    warning_records,
    yaml_quote,
)
from decoy.cli.scan import InputFormat
from decoy.cli.scanning import (
    DEFAULT_SCAN_ROWS,
    DETECTORS_OPTION,
    NER_MODEL_OPTION,
    header_option,
    is_fixed_width_path,
)
from decoy.cli.usage import check_preset_reads_header
from decoy.templates import get_template
from decoy.templates import template_names as _template_names
from decoy.ui import prompt
from decoy.ui.output import (
    OutputMode,
    OutputState,
    emit_error,
    emit_json,
    error_context,
    setup_output,
)
from decoy.ui.theme import accent, code, hint, success

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# `init FILE --preset generate` writes a snapshot beside a YAML config; it has no `.decoy` form.

_INIT_EPILOG = """\
Examples:

  decoy init members-mask --source data/members.csv --has-header
    The scan reads the file, picks a starter strategy per column, and writes
    pipelines/members-mask/pipeline.decoy. Each suggested rule ends with `?` and has a
    short note beside it. Check the line, then remove the `?`.
    `decoy init members.csv --has-header` names it `members`.

  decoy init orders --preset hipaa
    Scaffold pipelines/orders/pipeline.decoy from the HIPAA template. Add --yaml for
    pipelines/orders/pipeline.yaml.

  decoy init customers.csv orders.csv --has-header -o pipeline.decoy
    One scan of both files, one table each. Write the pipeline to a file of your choice, in or
    outside a project. Source paths are written relative to that file.

  decoy init members.csv --has-header --yaml
    Write pipeline.yaml instead of pipeline.decoy. A `-o` name that ends in .yaml does the same.
    The `-o` name picks the kind for a preset too: .decoy, .yaml or .yml.

  decoy init --preset generate -o -
    Print the generate template as .decoy text on stdout and nothing else there (--yaml: YAML).

  decoy init people.csv --preset generate --has-header -o gen/pipeline.yaml
    Fit people.csv, then write gen/people.snapshot.json and a generate config
    that names it. Both files are written together or not at all.

  decoy init orders --preset minimal --yes
    Skip confirmation when overwriting an existing pipeline.

Outside a project, `init` needs -o: run `decoy project new .` first to make the folder a project.
Pick another project with `decoy --project DIR init ...`.

See also: decoy project new, decoy validate, decoy run, decoy scan, decoy list templates.
"""


# Templates used by the wizard. Only the flat masking templates hold one file
# source and one file target to path-edit; `generate` has no source, so it is
# written unchanged.
_PATHED_PRESETS: tuple[str, ...] = ("minimal", "hipaa", "pci", "gdpr")


@dataclass(frozen=True)
class _Rendered:
    """A preset ready to write: its YAML (for rule counts and input checks), the text to write
    in the chosen kind, whether its config is keyed, and what to warn about."""

    yaml: str
    text: str
    keyed: bool
    warnings: tuple[LayoutWarning, ...]


def _render_preset(
    state: OutputState,
    preset: str,
    input_path: str | None,
    output_path: str | None,
    kind: ScaffoldKind,
    filename: str | None = None,
    read: tuple[Path | None, bool | None, Sequence[Path]] = (None, None, ()),
) -> _Rendered:
    """The preset as `kind`, with the wizard's paths when it was given them.

    YAML is the bundled body, path-edited. `.decoy` is the bundled `.decoy` body when the paths
    did not change anything. A path-adjusted preset renders the YAML first, reads that CLI-written
    text back, and compiles the mapping through `decoy_scaffold`, so the bundled comments are not
    kept (they describe the bundled paths).

    `filename` is the file being written: a keyed header prints its run line for that name. None
    (stdout) keeps the packaged default name.
    """
    body = _render(preset, input_path, output_path)
    config = _print_keyed_hint(state, body, say=False)
    keyed = _mask_secret_guidance.config_is_keyed(config)
    name = filename or f"pipeline.{kind}"
    source, has_header, sources = read  # the data file the columns come from
    own, warnings = None, ()
    if preset in _PATHED_PRESETS and source is not None:
        own, warnings = columns_from_file(state, config, source, has_header)
        warnings += extra_sources(sources)
    if own is not None:
        keyed = _mask_secret_guidance.config_is_keyed(own)
        what = "with your file's paths" + ("" if warnings else " and columns")
        body = own_yaml(state, preset, own, keyed, name, what)
        text = (
            body
            if kind == "yaml"
            else own_decoy(state, preset, own, keyed, name, what, decoy_scaffold)
        )
        return _Rendered(body, text, keyed, warnings)
    if kind == "yaml":
        text = _mask_secret_guidance.preset_with_filename(body, kind, name)
        return _Rendered(body, text, keyed, warnings)
    template = get_template(preset)
    assert template is not None  # `_render` raised for an unknown preset
    paths = None
    if preset in _PATHED_PRESETS and input_path and output_path:
        paths = (input_path, output_path)
    if paths is None or paths == (
        _template_path(template.body, "sources"),
        _template_path(template.body, "targets"),
    ):
        text = _mask_secret_guidance.preset_with_filename(template.decoy_body, kind, name)
        return _Rendered(body, text, keyed, warnings)
    what = "with the paths you gave"
    text = own_decoy(state, preset, config, keyed, name, what, decoy_scaffold)
    return _Rendered(body, text, keyed, warnings)


def _render(preset: str, input_path: str | None, output_path: str | None) -> str:
    """Build the YAML body for a preset, optionally rewriting its source and target paths.

    For flat masking presets (minimal/hipaa/pci/gdpr), substitute the wizard's
    chosen paths into the bundled template's first `sources:` and `targets:`
    entries. Every other preset is returned as-is.
    """
    template = get_template(preset)
    if template is None:
        raise PresetTemplateError(init_text.unknown_preset())
    body = template.body
    if preset in _PATHED_PRESETS and input_path and output_path:
        body = _replace_yaml_path(body, "sources", input_path)
        body = _replace_yaml_path(body, "targets", output_path)
    return body


# A plain-scalar value and an optional trailing comment; quoted values are replaced whole.
_PLAIN_VALUE_WITH_COMMENT = re.compile(r"(?P<value>[^'\"#][^#]*?)(?P<comment>[ \t]+#.*)?\Z")


def _entry_path_line(lines: list[str], key: str) -> int:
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


def _template_path(body: str, key: str) -> str:
    """The path of the first entry under a template's top-level `key:` block."""
    lines = body.splitlines(keepends=True)
    line = lines[_entry_path_line(lines, key)]
    return str(yaml.safe_load(line.split("path:", 1)[1]))


def _yaml_sources(body: str) -> list[str]:
    """The source path a rendered pipeline names, or none when it has no `sources:` entry."""
    try:
        return [_template_path(body, "sources")]
    except ValueError:
        return []


def _replace_yaml_path(body: str, key: str, new_path: str) -> str:
    """Rewrite the path of the first entry under the top-level `key:` block.

    Avoids a YAML round-tripper for two paths. A trailing comment on a plain value is
    kept. A template whose shape no longer matches raises instead of silently keeping
    its own path.
    """
    lines = body.splitlines(keepends=True)
    i = _entry_path_line(lines, key)
    prefix, rest = lines[i].split("path:", 1)
    ending = "\n" if rest.endswith("\n") else ""
    rest = rest.rstrip("\n").strip()
    match = _PLAIN_VALUE_WITH_COMMENT.match(rest)
    comment = (match.group("comment") or "") if match else ""
    lines[i] = f"{prefix}path: {yaml_quote(new_path)}{comment}{ending}"
    return "".join(lines)


def _rule_count(body: str) -> int:
    """Cheap count of mask/generate column entries so the JSON envelope
    can report it. CLI.3 (2026-06-02): templates moved from V1 `- column:`
    to V2 `- name:`; the counter follows."""
    return sum(1 for line in body.splitlines() if line.strip().startswith("- name:"))


# --- Source suffix rule shared by the preset path ---


_PLAIN_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


def _prints_as_a_name(name: str) -> bool:
    """Whether a printed command may name the pipeline: a plain word that no `validate`
    subcommand takes. Otherwise the command names the file."""
    from decoy.cli.validate import validate_app

    taken = {command.name for command in validate_app.registered_commands}
    return _PLAIN_NAME.fullmatch(name) is not None and name not in taken


def _scaffold_source(input_file: Path) -> dict[str, Any]:
    """`source_descriptor`, raising ValueError for a suffix the scaffolder does not support."""
    descriptor = source_descriptor(input_file)
    if descriptor is None:
        raise UnsupportedSourceError(init_text.unsupported_extension())
    return descriptor


def _init(
    ctx: typer.Context,
    tokens: list[str] = typer.Argument(
        None,
        metavar="[NAME|FILE...]",
        help=(
            "A short name, or one or more .csv, .tsv, .parquet or fixed-width files. With data "
            "files and no --preset, one scan reads them and scaffolds a pipeline in which every "
            "suggested rule ends with `?` and has a short note beside it."
        ),
        show_default=False,
    ),
    source: str = typer.Option(
        None,
        "--source",
        help="The data to scaffold from, when NAME is given.",
        show_default=False,
    ),
    out_arg: str = typer.Option(
        None,
        "--output",
        "-o",
        help=(
            "Write the pipeline here instead of pipelines/NAME/pipeline.decoy, in or outside "
            "a project. The name picks the kind: .decoy, .yaml or .yml. Use `-` to write to "
            "stdout (not with --json: exit 2)."
        ),
        show_default=False,
    ),
    yaml_: bool = typer.Option(
        False,
        "--yaml",
        help="Write YAML instead of .decoy (a scan scaffold or a preset). Not with a .decoy -o name.",
    ),
    preset: str = typer.Option(
        None,
        "--preset",
        help="Skip the preset prompt and use this template directly. A masking preset takes its columns from a Parquet file, or from a CSV or TSV with --has-header; else it writes its own. A fixed-width file goes through the scan instead: --layout and no --preset. No other scan flag (exit 2).",
        autocompletion=init_presets,
    ),
    has_header: bool | None = header_option(
        "Does row 1 of a CSV hold the names? Scan and generate require it; masking presets use it."
    ),
    column_names: str | None = typer.Option(
        None,
        "--column-names",
        help="Comma-separated names for one headerless CSV (needs --no-header: exit 2).",
    ),
    fmt: InputFormat | None = typer.Option(
        None, "--format", help="Input format: delimited, parquet or fixed-width (one file)."
    ),
    layout_arg: str | None = typer.Option(
        None, "--layout", help="Layout spec (YAML or JSON) for fixed-width input."
    ),
    rows: int | None = typer.Option(
        None, "--rows", help=f"Rows to scan per file (default {DEFAULT_SCAN_ROWS}); 0 reads all."
    ),
    detectors: str | None = DETECTORS_OPTION,
    ner_model: str | None = NER_MODEL_OPTION,
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Skip overwrite confirmation and replace an existing output.",
    ),
    json_: bool = typer.Option(
        False, "--json", help="Skip the wizard; emit a JSON record of what was written."
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Scaffold a starter pipeline in the current project.

    Use this inside a project (`decoy project new DIR`) to get a working pipeline you can run
    end to end, then edit the rules to match your data. The wizard is the only interactive
    prompt in the CLI -- every other command is one-shot.

    A key-named column in two or more csv or parquet files is set to `hash` in one namespace per
    group, if it is text or a whole number. A whole-number key of a Parquet file is read as text, as
    in a csv file (`read_as_text`), unless a related key such as a decimal must stay a number. A
    float or timezone-naive timestamp copy gets no `hash`; a note says why. Check each note.
    """
    state = setup_output(json_, quiet, verbose)
    given = list(tokens or [])
    # URLs and control characters are refused on the raw strings, before any Path is built.
    refuse_unusable_names(state, [*given, source, layout_arg, out_arg])
    out = Path(out_arg) if out_arg is not None else None
    layout = Path(layout_arg) if layout_arg is not None else None
    options = ScanOptions(
        has_header, column_names, fmt.value if fmt else None, layout, rows, detectors, ner_model
    )
    check_preset_reads_header(preset, _PATHED_PRESETS, has_header, given, source)
    scanned = classify_tokens(state, given, source, preset, options)  # before placement
    check_token_count(given, source, preset)
    kind, kind_refusal = scaffold_kind(out, yaml_)  # decided once, before any read
    many = len(given) > 1 or scanned
    # The classified source is admitted by `_source_check` inside placement; the explicit extra
    # files are admitted here, before placement derives a name or path from any of them.
    refuse_unusable_sources(state, [source, *(given[1:] if many else [])])
    # Placement is settled before anything is read, asked or written. Several files, an explicit
    # --format or a fixed-width suffix make the tokens inputs, never names; the name comes from file 1.
    argument, destination = resolve_destination(
        state,
        None if many else (given[0] if given else None),
        Path(given[0]) if many else (Path(source) if source else None),
        out,
        explicit_project(ctx),
        check_source=_source_check(state, preset, fmt),
        scan_name=preset is None,
        kind_of=lambda argument: "yaml" if _generate_snapshot(preset, argument.source) else kind,
    )
    input_file = argument.source
    # The paths init reads, never the pipeline name. A preset adds the source its YAML names.
    sources = [*([input_file] if input_file else []), *(Path(t) for t in given[1:] if many)]
    out = destination.yaml if destination.yaml is not None else Path("-")
    inputs = protected_inputs(out, sources, layout)
    if destination.yaml is not None:
        guard_init_outputs(state, [destination.yaml], inputs)  # early; the writer checks again
    if kind_refusal is not None:  # after the collision check, before any read
        refuse(state, text_of(kind_refusal), code=kind_refusal.code)
    if (
        preset == "generate"
        and input_file is not None
        and kind == "decoy"
        and out_arg not in (None, "-")
    ):
        refuse(state, init_text.snapshot_is_yaml())
    # What the user types next: the pipeline's name in a project, else the file.
    next_ref = (
        run_reference(destination.yaml, destination.name)
        if destination.is_member and destination.name and _prints_as_a_name(destination.name)
        else str(out)
    )
    shown = shown_path(out) if destination.yaml is not None else "-"

    fit_source = file_to_fit(state, preset, input_file, options)
    if fit_source is not None:
        from decoy.cli.gen import scaffold_generate

        # The scaffold makes its own folders inside its rollback; only check the link rule here.
        prepare(state, destination, make=False)
        scaffold_generate(state, fit_source, out, yes=yes, inputs=inputs)
        return

    # An input file without --preset scans, then scaffolds. --preset wins when both are given.
    if input_file is not None and preset is None:
        for extra in sources[1:]:
            _source_check(state, preset, fmt)(extra)
        replace = check_destination(state, destination, inputs, yes=yes)
        scaffold = build_scaffold(state, sources, destination, options, kind, decoy_scaffold)
        if destination.is_stdout:
            sys.stdout.write(scaffold.body)
            return
        prepare(state, destination)
        _write_yaml(state, out, scaffold.body, inputs, replace=replace)
        if report_scaffold(
            state, scaffold, destination, sources, out=out, next_ref=next_ref, shown=shown
        ):
            if scaffold.kind == "decoy":
                _say_keyed(state, scaffold.keyed)
            else:
                _print_keyed_hint(state, scaffold.body)
        return

    # Validate --preset early so the error path is consistent across modes.
    if preset is not None and preset not in _template_names():
        from difflib import get_close_matches

        guess = get_close_matches(preset, _template_names(), n=1, cutoff=0.5)
        emit_error(
            state,
            "init",
            init_text.unknown_preset(),
            hint=(
                init_text.did_you_mean_preset(guess[0]) if guess else init_text.list_presets_hint()
            ),
            context=error_context(did_you_mean=operands.owned(guess[0]) if guess else None),
        )
        raise typer.Exit(code=EXIT_INPUT)

    if destination.is_stdout:
        given = _preset_paths(state, input_file, destination)
        _template_to_stdout(state, preset, kind, given, (input_file, has_header, sources))
        return

    replace = confirm_overwrites(
        state,
        [out],
        yes=yes,
        refuse_existing=lambda: _refuse_overwrite(state),
    )

    # A source named with a template: its paths go into the pathed presets.
    given_in, given_out = _preset_paths(state, input_file, destination)

    # --json, --quiet, or a preset with its file and --yes: nothing to ask.
    unasked = yes and preset is not None and input_file is not None
    if state.mode is not OutputMode.default or unasked:
        chosen = preset or "minimal"  # `--json` with no preset takes the default one
        read = (input_file, has_header, sources)
        rendered = _render_preset(state, chosen, given_in, given_out, kind, next_ref, read)
        inputs = protected_inputs(out, sources, layout, _yaml_sources(rendered.yaml))
        prepare(state, destination)
        _write_yaml(state, out, rendered.text, inputs, replace=replace)
        if state.mode is OutputMode.json:
            emit_json(
                state,
                {
                    "command": "init",
                    "status": "ok",
                    "out": str(out),
                    "preset": chosen,
                    "rule_count": _rule_count(rendered.yaml),
                    **(
                        {"warnings": warning_records(warned)}
                        if (warned := rendered.warnings)
                        else {}
                    ),
                    **placed_members(destination),
                },
            )
        elif state.mode is not OutputMode.quiet:
            _say_written(state, chosen, shown, next_ref, rendered)
        return

    # Interactive Q&A.
    state.console.print(accent("decoy init"), "-- starter pipeline scaffold")
    state.console.print(hint("press Enter to accept the default in [brackets]."))
    state.console.print()

    if preset is None:
        choices = " | ".join(_template_names())
        chosen = prompt.ask(f"Preset ({choices})", default="minimal").strip().lower()
        while chosen not in _template_names():
            emit_error(
                state,
                "init",
                init_text.unknown_preset(),
                hint=init_text.pick_preset_hint(_template_names()),
            )
            chosen = prompt.ask("Preset", default="minimal").strip().lower()
    else:
        chosen = preset

    try:
        if chosen in _PATHED_PRESETS:
            # Defaults are the template's own paths, so Enter writes what --quiet writes.
            body = _render(chosen, None, None)
            template_in = _template_path(body, "sources")
            # A default built from the input file the user named is an operand: the question
            # names its role, and Enter still takes it.
            typed_in = prompt.ask(
                "Input CSV path",
                default=str(input_file) if input_file else template_in,
                hide_default=input_file is not None,
            )
            output_path = prompt.ask(
                "Output CSV path",
                default=given_out or _template_path(body, "targets"),
                hide_default=given_out is not None,
            )
            # Raw strings first: a URL (and any credential in it) must not reach a Path or the YAML.
            refuse_unusable_names(state, [typed_in, output_path])
            refuse_unusable_sources(state, [typed_in])
            # A typed path is relative to the current folder; the YAML lives elsewhere. Only the
            # template's own placeholder, accepted unchanged, is written as it is, and the YAML
            # then reads it from its own folder, so that is the file to protect.
            kept = input_file is None and typed_in == template_in
            input_path = typed_in if kept else source_text(Path(typed_in), destination)
            read = (None if kept else Path(typed_in), has_header, sources)
            rendered = _render_preset(state, chosen, input_path, output_path, kind, next_ref, read)
            typed = [] if kept else [Path(typed_in)]
            inputs = protected_inputs(out, [*sources, *typed], layout, _yaml_sources(rendered.yaml))
        else:
            rendered = _render_preset(state, chosen, None, None, kind, next_ref)
            inputs = protected_inputs(out, sources, layout, _yaml_sources(rendered.yaml))
    except ValueError as exc:
        emit_error(state, "init", text_of(exc))
        raise typer.Exit(code=EXIT_RUNTIME) from None

    prepare(state, destination)
    _write_yaml(state, out, rendered.text, inputs, replace=replace)

    state.console.print()
    _say_written(state, chosen, shown, next_ref, rendered)


def _say_written(
    state: OutputState, preset: str, shown: str, next_ref: str, rendered: _Rendered
) -> None:
    state.console.print(success("OK"), "wrote", code(shown), "(preset:", code(preset) + ")")
    print_warnings(state, rendered.warnings)
    state.console.print(
        hint("Next:"), code(_mask_secret_guidance.validate_command(next_ref)), soft_wrap=True
    )
    _say_keyed(state, rendered.keyed)


def _write_yaml(
    state: OutputState, out: Path, body: str, inputs: list[Path], *, replace: Collection[Path]
) -> None:
    """The one write of a pipeline YAML: guarded, atomic and owner-only, through the init choke point.

    `replace` holds the outputs whose overwrite was confirmed (`--yes` or the prompt); any other
    file is created only if still absent.
    """
    failed: SafeText | None = None
    lost = False
    try:
        publish_init_files(
            state, [LocalTarget(out, body.encode("utf-8"), private=True)], inputs, replace=replace
        )
    except AtomicWriteError as exc:
        failed, lost = (
            init_text.scaffold_not_written(exc),
            exc.code == ATOMIC_TARGET_EXISTS,
        )
    if lost:  # created by someone else while the scan ran
        refuse(state, init_text.output_exists(), code=OUTPUT_EXISTS)
    if failed is not None:
        refuse(state, failed, exit_code=EXIT_RUNTIME)


def _source_check(
    state: OutputState, preset: str | None, fmt: InputFormat | None
) -> Callable[[Path], object]:
    """The check a classified source gets before placement: table-identity admission, then the
    suffix rule (fixed text for an unknown suffix).

    A scan reads any suffix that `--format` or a fixed-width suffix names, so it skips those;
    generate reads no suffix; any other preset keeps the strict rule.
    """

    def check(path: Path) -> object:
        refuse_unusable_sources(state, [str(path)])
        scan = preset is None and (fmt is not None or is_fixed_width_path(path))
        return None if scan or preset == "generate" else _supported_format(state, path)

    return check


def _supported_format(state: OutputState, source: Path) -> str:
    """The source's file format, or exit 1 with the fixed unsupported-extension text."""
    unsupported: SafeText | None = None
    file_format = ""
    try:
        file_format = _scaffold_source(source)["format"]
    except UnsupportedSourceError as exc:
        unsupported = text_of(exc)
    if unsupported is not None:
        emit_error(state, "init", unsupported)
        raise typer.Exit(code=EXIT_INPUT)
    return file_format


def _preset_paths(
    state: OutputState, source: Path | None, destination: Placement
) -> tuple[str | None, str | None]:
    """The source and target paths for a template, when a source file was named."""
    if source is None:
        return None, None
    file_format = _supported_format(state, source)
    return source_text(source, destination), target_text(source, file_format)


def _refuse_overwrite(state: OutputState) -> NoReturn:
    """`--json` and `--quiet` cannot ask before overwriting: refuse and name the flag."""
    emit_error(state, "init", init_text.output_exists(), hint=init_text.output_exists_hint())
    raise typer.Exit(code=EXIT_INPUT)


def _template_to_stdout(
    state: OutputState,
    preset: str | None,
    kind: ScaffoldKind,
    paths: tuple[str | None, str | None],
    read: tuple[Path | None, bool | None, Sequence[Path]],
) -> None:
    """`-o -` with a template: the text alone on stdout, every other line on stderr.

    No wizard: its prompts would land on stdout beside the text. `--json` also wants stdout;
    the flag table refuses that pair from argv before this runs.
    """
    chosen = preset or "minimal"
    rendered = _render_preset(state, chosen, *paths, kind, read=read)
    sys.stdout.write(rendered.text)
    sys.stdout.flush()
    if state.mode is not OutputMode.quiet:
        state.err_console.print(success("OK"), "printed preset", code(chosen))
        print_warnings(state, rendered.warnings)
        _say_keyed(state, rendered.keyed, to_stderr=True)


def _generate_snapshot(preset: str | None, source: Path | None) -> bool:
    """True for `init FILE --preset generate`: it fits the file and writes YAML plus a snapshot."""
    return preset == "generate" and source is not None


def _print_keyed_hint(
    state: OutputState, body: str, *, to_stderr: bool = False, say: bool = True
) -> dict[str, Any]:
    """Read back the YAML the CLI wrote, say the keyed hint when asked, and return the mapping.

    The one reader of CLI-written pipeline YAML in this module, so the config-load allowlist
    holds one entry for it.
    """
    import yaml as _yaml

    config = _yaml.safe_load(body)
    if say:
        _say_keyed(state, _mask_secret_guidance.config_is_keyed(config), to_stderr)
    return config


def _say_keyed(state: OutputState, keyed: bool, to_stderr: bool = False) -> None:
    """The one terminal line for a keyed pipeline: it needs a mask secret to run."""
    if keyed:
        console = state.err_console if to_stderr else state.console
        console.print(hint("Keyed:"), _mask_secret_guidance.INIT_HINT, markup=False)


INIT_EPILOG = _INIT_EPILOG


def init_command():  # exported for __main__
    return _init
