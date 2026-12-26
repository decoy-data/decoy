"""`decoy convert FILE`: a YAML pipeline as `.decoy`, or a `.decoy` pipeline as YAML.

The direction follows the input's kind. YAML in: the converter writes the program and checks
that it compiles back to the same pipeline, or refuses and names why. `.decoy` in: the
pipeline goes through the gate's config layer first (the engine's schema check, the plan checks
and the review marks), so a program with a problem or a rule still marked `?` is refused and no
YAML is written.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any, NamedTuple

import typer

from decoy._config_file import (
    ConfigFileError,
    PipelineFile,
    is_decoy_path,
    is_loader_code,
    load_pipeline,
    place_text,
    read_decoy_text,
)
from decoy._safe_messages import checked
from decoy.cli.gate import GateFinding, run_config_gate
from decoy.cli.io import LayoutError, OutputPlacement, find_project, other_member_file
from decoy.cli.lang._shared import (
    Problem,
    config_problems,
    publish_text,
    refuse,
    refuse_read,
)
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


class DecoyFingerprints(NamedTuple):
    """The two digests of one `.decoy` revision: of the bytes read, and of its compiled YAML."""

    source: str  # `sha256:<hex>`, the form of `pipeline_fingerprint`
    compiled: str  # bare hex: `compiled_pipeline_fingerprint`


def decoy_fingerprints(source_sha256: str, config: dict[str, Any]) -> DecoyFingerprints:
    """The fingerprints of a parsed `.decoy` pipeline. `source_sha256` is the hex digest of the
    bytes `config` was compiled from.

    `compiled` is the SHA-256 of `emit_yaml(config)` in UTF-8, the bytes `decoy convert -o`
    writes, so a reviewer can make the same digest from the pipeline file. As in in-toto and
    SLSA provenance, the digest identifies a build input and the record does not carry it.
    """
    from decoy.lang import emit_yaml

    compiled = hashlib.sha256(emit_yaml(config).encode("utf-8")).hexdigest()
    return DecoyFingerprints(f"sha256:{source_sha256}", compiled)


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


def _converted(state: OutputState, file: Path, out_dir: Path | None) -> str:
    """The converted text, or a refusal that exits."""
    failure: ConfigFileError | OSError | None = None
    converted: str | None = None
    problems: list[Problem] = []
    try:
        if is_decoy_path(file):
            converted, problems = _to_yaml(file, out_dir)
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
    out_dir: Path | None = typer.Option(
        None,
        "--out-dir",
        help=(
            "For a .decoy input: check the output layout as `decoy run --out-dir` does. "
            "Writes nothing there and does not change the YAML."
        ),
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
    converted = _converted(state, file, out_dir)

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


def _to_yaml(file: Path, out_dir: Path | None) -> tuple[str | None, list[Problem]]:
    """The compiled YAML of a `.decoy` file, or the problems that stop it. Reads the file once."""
    text = read_decoy_text(file)
    # A file the loader refuses raises here; `_converted` prints its typed problems.
    pipeline = load_pipeline(file, text=text)
    result = run_config_gate(file, text, OutputPlacement.for_out_dir(out_dir))
    errors = [f for f in result.findings if f.severity == "error"]
    if errors:
        # The gate's order stays: schema findings first, the `?` marks last. A loader finding is
        # a mark; it takes the next typed problem the loader built for the marks, in order.
        marks = iter(
            config_problems(ConfigFileError.from_problems(pipeline.unreviewed))
            if pipeline.unreviewed
            else []
        )
        return None, [next(marks) if is_loader_code(f.code) else _gate_problem(f) for f in errors]
    from decoy.lang import emit_yaml

    return emit_yaml(pipeline.config), []


def _gate_problem(finding: GateFinding) -> Problem:
    """An engine finding as a problem, led by the line of its construct when the file knows it."""
    text = place_text(checked(finding.message, site="cli.lang_convert"), finding.position)
    hint = None if finding.hint is None else checked(finding.hint, site="cli.lang_convert")
    return Problem(finding.code, text, hint)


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
