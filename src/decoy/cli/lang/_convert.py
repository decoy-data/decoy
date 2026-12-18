"""`decoy convert FILE`: a YAML pipeline as `.decoy`, or a `.decoy` pipeline as YAML.

The direction follows the input's kind. YAML in: the converter writes the program and checks
that it compiles back to the same pipeline, or refuses and names why. `.decoy` in: the
pipeline goes through the gate's config layer first (the engine's schema check, the plan checks
and the review marks), so a program with a problem or a rule still marked `?` is refused and no
YAML is written.
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from decoy._config_file import (
    ConfigFileError,
    ConfigProblem,
    PipelineFile,
    is_decoy_path,
    is_loader_code,
    load_pipeline,
    read_decoy_text,
)
from decoy._safe_messages import checked, legacy_text
from decoy.cli.gate import GateFinding, run_config_gate
from decoy.cli.io import LayoutError, find_project, other_member_file
from decoy.cli.lang._shared import Problem, publish_text, refuse, refuse_read
from decoy.ui.output import OutputMode, OutputState, emit_json, setup_output
from decoy.ui.theme import success, warn
from decoy.ui.usage_text import TypedBadParameter, safe_text_class

CONVERT_EPILOG = """\
Examples:

  decoy convert pipeline.yaml                   Print the pipeline as a .decoy program.

  decoy convert pipeline.yaml -o pipeline.decoy  Write it to a file.

  decoy convert pipeline.decoy                  Print the compiled YAML.

  decoy convert pipeline.decoy -o pipeline.yaml --json   Write it and print a JSON result.
"""


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def _check_usage(file: Path, output: Path | None) -> None:
    """Refuse an `-o` that would lose or mislabel a file: usage errors, exit 2."""
    if output is None:  # `--json` without `--output` is a flag rule, refused before this runs
        return
    if _same_file(file, output):
        raise TypedBadParameter(lambda: safe_text_class().const("-o names the input file."))
    if is_decoy_path(output) == is_decoy_path(file):
        raise TypedBadParameter(
            lambda: safe_text_class().const(
                "-o must name a YAML file for a .decoy input, and a .decoy file for a YAML input."
            )
        )


def _converted(state: OutputState, file: Path) -> str:
    """The converted text, or a refusal that exits."""
    failure: ConfigFileError | OSError | None = None
    converted: str | None = None
    problems: list[Problem] = []
    try:
        if is_decoy_path(file):
            converted, problems = _to_yaml(file)
        else:
            converted, problems = _to_decoy(load_pipeline(file))
    except (ConfigFileError, OSError) as exc:
        failure = exc
    if failure is not None:
        refuse_read(state, "convert", failure)
    if converted is None:
        refuse(state, "convert", problems)
    return converted


def _warn_if_ambiguous(state: OutputState, output: Path) -> None:
    """After a publish into a member folder, say when the other member file is still there.

    The folder then fails every lookup with `layout.pipeline_file_ambiguous`. The warning is fixed
    text on stderr, so `--json` stdout stays one record.
    """
    try:
        project = find_project(output.resolve().parent, None)
    except LayoutError:
        return
    if project.implicit or other_member_file(project.root, output) is None:
        return
    state.err_console.print(
        warn("warning:"),
        "this pipeline folder now holds both a YAML and a .decoy file, so it is ambiguous until "
        "you remove one.",
        markup=False,
    )


def convert_command(
    file: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="A YAML pipeline, or a .decoy pipeline.",
        show_default=False,
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Write the result to this file instead of stdout."
    ),
    json_: bool = typer.Option(
        False, "--json", help="Emit a JSON result instead of text. Needs -o."
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logs on stderr."),
) -> None:
    """Convert a pipeline between YAML and the .decoy language.

    A `.decoy` file becomes the YAML it compiles to, after the engine's own checks. A YAML file
    becomes a `.decoy` program, checked to compile back to the same pipeline. The command
    refuses, with a reason that names no value from the file, rather than write anything it
    cannot express. A `.decoy` file with a rule still marked `?` is refused: YAML cannot keep
    the mark.
    """
    state = setup_output(json_, quiet, verbose)
    _check_usage(file, output)
    from_decoy = is_decoy_path(file)
    converted = _converted(state, file)

    if output is not None:
        publish_text(state, "convert", output, converted)
        _warn_if_ambiguous(state, output)
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "convert",
                "status": "ok",
                "from": "decoy" if from_decoy else "yaml",
                "to": "yaml" if from_decoy else "decoy",
                "output": str(output),
            },
        )
    elif state.mode is OutputMode.default:
        if output is None:
            sys.stdout.write(converted)
        else:
            state.console.print(success("Wrote"), str(output), markup=False)


def _to_yaml(file: Path) -> tuple[str | None, list[Problem]]:
    """The compiled YAML of a `.decoy` file, or the problems that stop it. Reads the file once."""
    text = read_decoy_text(file)
    result = run_config_gate(file, text)
    errors = [f for f in result.findings if f.severity == "error"]
    if errors:
        return None, [_gate_problem(f) for f in errors]
    from decoy.lang import emit_yaml

    return emit_yaml(load_pipeline(file, text=text).config), []


def _gate_problem(finding: GateFinding) -> Problem:
    """A gate finding as a problem. A loader finding already leads with its line; an engine
    finding gets the line of its construct when the file knows it."""
    if is_loader_code(finding.code):
        return Problem(
            finding.code,
            legacy_text(finding.text),
            None if finding.hint_text is None else legacy_text(finding.hint_text),
        )
    place = ConfigProblem(finding.code, finding.text, finding.position)
    return Problem(
        finding.code,
        legacy_text(place.text),
        None if finding.hint_text is None else legacy_text(finding.hint_text),
    )


def _to_decoy(pipeline: PipelineFile) -> tuple[str | None, list[Problem]]:
    """The `.decoy` program for a YAML pipeline, or the reason it cannot be written."""
    from decoy.lang import ConvertError, convert_config

    refusal: ConvertError | None = None
    try:
        return convert_config(pipeline.config), []
    except ConvertError as exc:
        refusal = exc
    # Built after the handler closes, so the refusal carries no `__context__`.
    diagnostic = refusal.diagnostic
    return None, [Problem(diagnostic.code, checked(diagnostic.text, site="cli.lang_convert"))]
