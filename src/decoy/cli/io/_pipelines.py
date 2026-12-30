"""The one parser and resolver of a pipeline argument: a path, or a name under `pipelines/`.

`parse_pipeline_token` is the Typer callback every pipeline parameter uses (the sentry in
`tests/sentry/io_policy/test_pipeline_argument.py` walks the app and holds the line). It only
classifies the token, so a path-shaped token that does not exist still fails as an input error
(exit 1). `resolve_pipeline` runs first in each command body, after output
setup, so a refusal exits 1 inside the command's own `--json` envelope. It never reads the YAML:
the command does that as it always has.

A name must pass the engine's name rule before it is joined under `<root>/pipelines/`, and the
YAML it finds must stay inside the physical `pipelines/` folder, so neither `..` nor a symlink
reaches a file outside it. The project is `--project`, else `DECOY_PROJECT`, else the walk from
the current folder; `explicit_project` is the only reader of that variable. `DECOY_PROJECT` is
ignored for a path, because it is ambient; `--project` is checked against the path's own project.

Typer vendors Click, so the root `--project` value is read from the context Typer hands a
parameter callback, not from a global.
"""

from __future__ import annotations

import difflib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, overload

import typer

from decoy import operands
from decoy._config_file import PIPELINE_SUFFIXES, ConfigFileError, load_config_mapping
from decoy._safe_messages import message_of, store_text, text_of
from decoy.cli.completers import pipeline_names
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io._layout import pipeline_folder, project_out_folder, same_path
from decoy.cli.io._layout_errors import (
    INPUT_MISSING,
    INPUT_UNREADABLE,
    INPUT_WRONG_KIND,
    LATEST_INVALID,
    OUTPUT_PATH_IS_SOURCE,
    PIPELINE_NAME_INVALID,
    PIPELINE_UNKNOWN,
    PROJECT_MISMATCH,
    PROJECT_NOT_FOUND,
    Label,
    LayoutError,
    LayoutWarning,
    Phrase,
    RawPath,
)
from decoy.cli.io._member_file import (
    PIPELINES_DIR,
    is_valid_name,
    member_file,
    planned_member,
    project_relative_posix,
)
from decoy.cli.io._placement import output_over_source
from decoy.cli.io._pointer import read_latest
from decoy.cli.io._project import GITIGNORE_NAME, Project, find_project
from decoy.cli.io._run_id import is_run_id
from decoy.cli.io._run_outputs import OutputKind, RunOutput
from decoy.cli.io._source_facts import source_inputs
from decoy.safe_url import NOT_SHOWN
from decoy.ui.output import OutputMode, OutputState, emit_error


@dataclass(frozen=True)
class PipelineToken:
    """A pipeline argument as typed, classified, with the root `--project` value."""

    raw: str
    kind: str  # "path" or "name"
    project_flag: Path | None = None

    def __str__(self) -> str:
        return self.raw


@dataclass(frozen=True)
class PipelineRef:
    """A resolved pipeline. `project` is None for a path given without `--project`."""

    yaml: Path
    project: Project | None
    name: str | None
    given_as: str
    # The project's only member, picked because the command named none (`decoy run`, bare).
    only_member: bool = False


@dataclass(frozen=True)
class PipelineEntry:
    """A member of a project: `pipelines/<name>/pipeline.yaml` or `pipeline.decoy`."""

    name: str
    yaml: Path


def project_flag(ctx: typer.Context | None) -> Path | None:
    """The root `--project DIR` value, None when it was not given."""
    if ctx is None:
        return None
    value = ctx.find_root().params.get("project")
    return None if value is None else Path(value)


def _env_project() -> Path | None:
    raw = os.environ.get("DECOY_PROJECT", "")
    # Recorded here, at the one reader, because the environment is not a parsed parameter.
    operands.record(raw, operands.Source.ENVIRONMENT)
    return Path(raw) if raw.strip() else None


def _select(flag: Path | None) -> Path | None:
    return flag if flag is not None else _env_project()


def explicit_project(ctx: typer.Context | None) -> Path | None:
    """The project named outside the pipeline path: `--project`, else a non-empty `DECOY_PROJECT`.

    None means "walk from the current folder". `find_project` takes this as its `explicit`.
    """
    return _select(project_flag(ctx))


def explicit_via(ctx: typer.Context | None) -> str:
    """How `explicit_project` got its value: `flag` for `--project`, else `env`."""
    return "flag" if project_flag(ctx) is not None else "env"


def looks_like_path(raw: str) -> bool:
    """True for a token with a separator, a pipeline-file suffix, or `-`: a path, not a name."""
    return raw == "-" or "/" in raw or "\\" in raw or raw.lower().endswith(PIPELINE_SUFFIXES)


INPUT_PATHS_META = "decoy.input.refusals"


def _operand(_raw: str | Path) -> RawPath:
    """What a refusal names in place of the operand: the fixed label, always. An operand the
    user typed is never echoed in a refusal, whether or not it exists (a character check cannot
    tell a credential from a file name). This is the one helper every refusal site uses."""
    return RawPath(NOT_SHOWN)


class InputPathRefusal(LayoutError):
    """A file or folder the command line names is missing, the wrong kind or unreadable.

    The command line is well formed and what it points at is wrong, so it exits 1 (it is a
    `LayoutError`, which `exit_code_for` maps to `EXIT_INPUT`). Built by `path_problem`, raised
    after parsing and rendered once by the crash guard through `emit_error`, so `--json` is known.
    """

    def __init__(self, error: LayoutError) -> None:
        text = message_of(error)
        super().__init__(error.code, str(text))
        store_text(self, text)


def path_problem(
    raw: str | Path,
    *,
    exists: bool = True,
    file_okay: bool = True,
    dir_okay: bool = True,
    readable: bool = True,
) -> InputPathRefusal | None:
    """The one check of a file or folder the command line names: the refusal, or None.

    The same rules as Click's `Path` type (`exists`, `file_okay`, `dir_okay`, `readable`), but a
    failure is an input problem (exit 1), not Click's usage error (exit 2). Pure: it never
    prints or exits. The caller raises it after parsing, and the crash guard renders it once.
    """
    try:
        is_dir = stat.S_ISDIR(Path(raw).stat().st_mode)
    except OSError:  # absent, or a name the system cannot look up (too long): as Click treats it
        return InputPathRefusal(INPUT_MISSING.error(path=_operand(raw))) if exists else None
    if is_dir and not dir_okay:
        return InputPathRefusal(INPUT_WRONG_KIND.error(path=_operand(raw), want_folder=False))
    if not is_dir and not file_okay:
        return InputPathRefusal(INPUT_WRONG_KIND.error(path=_operand(raw), want_folder=True))
    if readable and not os.access(raw, os.R_OK):
        return InputPathRefusal(INPUT_UNREADABLE.error(path=_operand(raw)))
    return None


def folder_blocked(folder: str | Path) -> InputPathRefusal | None:
    """The refusal when `folder` cannot be a folder because it, or a part above it, is a file.
    A folder that does not exist yet passes."""
    path = Path(folder)
    existing = next((p for p in (path, *path.parents) if os.path.lexists(p)), None)
    if existing is None:
        return None
    return path_problem(existing, exists=False, file_okay=False, readable=False)


def _note_input_problem(ctx: typer.Context, raw: str) -> None:
    """Keep the raw pipeline token for the check after parsing (`__main__._check_inputs`).

    A parameter callback runs before `--json` is parsed and before leftover arguments are
    refused, so it stores a plain fact and builds no diagnostic (and so loads no engine).
    """
    ctx.meta.setdefault(INPUT_PATHS_META, []).append(raw)


def token_kind(raw: str) -> str:
    """ "path" or "name": the one predicate that classifies a pipeline token.

    A token with a separator, a pipeline-file suffix or `-` is a path, and so is an existing file
    (even one named like a pipeline). Anything else is a name. The parser and `run_reference` both
    ask here, so there is no second copy of the rule.
    """
    return "path" if looks_like_path(raw) or os.path.isfile(raw) else "name"


def run_reference(yaml: Path | None, name: str | None) -> str:
    """What to type after `decoy run` to reach the member file `init` writes at `yaml`.

    It keeps no rules of its own: the short member `name` is printed only when `resolve_token`,
    the resolver `run` uses, takes that token from the current folder and environment to this
    file (`yaml` is not there yet, so it is passed as `planned`). Any refusal, any other file and
    any path-shaped token print the file's path, which `run` reads as a path from anywhere.
    """
    if yaml is None:
        return "-"
    if name is None:
        return str(yaml)
    try:
        ref = resolve_token(PipelineToken(name, token_kind(name), None), planned=yaml)
    except LayoutError:
        return str(yaml)
    same = ref.given_as == "name" and ref.yaml.resolve() == yaml.resolve()
    return name if same else str(yaml)


def parse_pipeline_token(ctx: typer.Context, value: str | None) -> PipelineToken | None:
    """Classify a pipeline argument. The declared parameter type stays `str`.

    An existing file is a path, even one named like a pipeline. A token with a separator or a
    pipeline-file suffix (`.yaml`, `.yml`, `.decoy`) is a path and must exist
    (exit 1, checked after parsing). Anything else is a name.
    """
    if value is None:
        return None
    flag = project_flag(ctx)
    kind = token_kind(value)
    if kind == "path":
        _note_input_problem(ctx, value)
    return PipelineToken(value, kind, flag)


def pipeline_argument(*, help: str, optional: bool = False) -> Any:
    """The `typer.Argument` of a pipeline parameter: the one declaration every command shares.

    `optional` is for `run`, which picks the project's only pipeline when none is given.
    """
    return typer.Argument(
        None if optional else ...,
        callback=parse_pipeline_token,
        autocompletion=pipeline_names,
        help=help,
    )


def pipeline_option(default: Any, *names: str, help: str) -> Any:
    """The `typer.Option` of a pipeline parameter (`--config`), required with `...`."""
    return typer.Option(
        default, *names, callback=parse_pipeline_token, autocompletion=pipeline_names, help=help
    )


def out_dir_option() -> Any:
    """The `--out-dir DIR` option of `run` and `tokenize`: one declaration, one help text."""
    return typer.Option(
        None,
        "--out-dir",
        metavar="DIR",
        help=(
            "Write relative output paths into DIR instead of a new run folder under "
            "out/<pipeline>/. DIR is relative to the current folder and is made owner-only "
            "if missing. No run id, LATEST or current link; files there are overwritten. "
            "Absolute output paths are unchanged."
        ),
    )


def list_pipelines(project: Project) -> list[PipelineEntry]:
    """The project's members by name: valid names whose file passes the same checks as a lookup.

    Raises `LayoutError` for a folder that holds both file kinds, so no member is hidden.
    """
    try:
        folders = sorted(os.listdir(project.root / PIPELINES_DIR))
    except OSError:
        return []
    found = ((n, member_file(project.root, n)) for n in folders if is_valid_name(n))
    return [PipelineEntry(n, y) for n, y in found if y is not None]


@dataclass(frozen=True)
class RunHistory:
    """The newest run folder and the last clean run of one pipeline, read from `out/<name>/`."""

    last_run: str | None
    last_clean: str | None
    warnings: tuple[LayoutWarning, ...] = ()


def _is_plain_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _contained_history_folder(root: Path, name: str) -> Path | None:
    """`out/<name>/` when no link is on the way and it lies inside the project, else None.

    A linked `out/` or pipeline folder would report another place's runs as this project's.
    """
    out = project_out_folder(root)
    folder = pipeline_folder(root, name)
    try:
        if out.is_symlink() or folder.is_symlink():
            return None
        return folder if folder.resolve().is_relative_to(root.resolve()) else None
    except (OSError, RuntimeError):
        return None


def run_history(root: Path, name: str) -> RunHistory:
    """Run ids of pipeline `name`: the newest well-formed folder, and `LATEST` when it checks out.

    Folders that are not run ids (or are links) are ignored, and so is a history folder that
    is a link or lies outside the project. A `LATEST` that is not a run id, or names no run
    folder, is ignored with `layout.latest_invalid`. Reads only; nothing is made.
    """
    folder = _contained_history_folder(root, name)
    if folder is None:
        return RunHistory(None, None)
    try:
        found = os.listdir(folder)
    except OSError:
        found = []
    runs = sorted(r for r in found if is_run_id(r) and _is_plain_dir(folder / r))
    latest = read_latest(folder)
    if latest is None or latest in runs:
        return RunHistory(runs[-1] if runs else None, latest)
    return RunHistory(runs[-1] if runs else None, None, (LATEST_INVALID.warning(path=folder),))


def _by_path(token: PipelineToken) -> PipelineRef:
    yaml = Path(token.raw)
    if token.project_flag is None:
        return PipelineRef(yaml, None, None, "path")
    given = find_project(None, token.project_flag)
    walked = find_project(yaml.resolve().parent, None)
    if not same_path(walked.root, given.root):
        raise PROJECT_MISMATCH.error(path=_operand(token.raw), actual=walked.root, given=given.root)
    return PipelineRef(yaml, given, None, "path")


def _by_name(token: PipelineToken, planned: Path | None = None) -> PipelineRef:
    name = token.raw
    if not is_valid_name(name):
        raise PIPELINE_NAME_INVALID.error(name=name)
    via = "flag" if token.project_flag is not None else "env"
    project = find_project(None, _select(token.project_flag), via=via)
    if project.implicit:
        raise PROJECT_NOT_FOUND.error(where=Phrase.CURRENT_FOLDER)
    if (
        member_file(project.root, name) is None
        and planned_member(project.root, name, planned) is None
    ):
        # The listed names are the project's own pipelines (the reader), so they show even when
        # the same word was typed elsewhere on the command line.
        names = [operands.owned(entry.name) for entry in list_pipelines(project)]
        close = difflib.get_close_matches(name, names, n=1)
        raise PIPELINE_UNKNOWN.error(
            name=name,
            root=project.root,
            known=names,
            close=close[0] if close else None,
        )
    return member_ref(project, name, planned)


def _owned(project: Project, name: str, yaml: Path) -> None:
    """Raise `layout.project_mismatch` when a walk from `yaml` ends in another project.

    Placement walks up from the YAML's folder. A marker or `.git` inside `pipelines/<name>/`
    would put outputs in another project than the one selected. The walk starts at the nearest
    folder that exists: `find_project` reads the device of each folder, and a missing one would
    end the walk early. A missing folder holds no marker, so the answer is the same.
    """
    start = yaml.resolve().parent
    while not start.exists() and start.parent != start:
        start = start.parent
    walked = find_project(start, None)
    if not same_path(walked.root, project.root):
        shown = yaml.relative_to(project.root) if yaml.is_relative_to(project.root) else yaml
        raise PROJECT_MISMATCH.error(path=shown, actual=walked.root, given=project.root)


def member_ref(project: Project, name: str, planned: Path | None = None) -> PipelineRef:
    """The `PipelineRef` of a listed member, after the check that no nested marker moves it.

    That is refused for a name given on the command line and for one picked from
    `list_pipelines` alike. `planned` is a member file `init` is about to write; an existing
    file still wins over it.
    """
    yaml = member_file(project.root, name) or planned_member(project.root, name, planned)
    if yaml is None:
        raise PIPELINE_UNKNOWN.error(name=name, root=project.root, known=(), close=None)
    _owned(project, name, yaml)
    return PipelineRef(yaml, project, name, "name")


def resolve_token(token: PipelineToken, *, planned: Path | None = None) -> PipelineRef:
    """Resolve a parsed token to its YAML and project, or raise `LayoutError`. No output.

    The one resolver: `resolve_pipeline` (so `run`) and `run_reference` (so `init`'s printed line)
    both call it. `planned` is for `init` only: a member file that will exist, not yet written.
    """
    if token.kind == "path":
        return _by_path(token)
    return _by_name(token, planned)


@overload
def resolve_pipeline(token: str, state: OutputState, command: str) -> PipelineRef: ...
@overload
def resolve_pipeline(token: str | None, state: OutputState, command: str) -> PipelineRef | None: ...
def resolve_pipeline(token: str | None, state: OutputState, command: str) -> PipelineRef | None:
    """Find the pipeline's YAML (and project) for a parsed token, or exit 1 with a `layout.*` code.

    `token` is what `parse_pipeline_token` returned (typed `str` like the parameter); a plain
    string, as a direct call passes, is taken as a path. `None` passes through.
    """
    if token is None:
        return None
    parsed = token if isinstance(token, PipelineToken) else PipelineToken(str(token), "path")
    try:
        return resolve_token(parsed)
    except LayoutError as exc:
        failure = exc
    # Emitted and raised here, outside the handler, so the refusal carries no chained context.
    # This is the one emitter of a pipeline-argument refusal; `command` is a literal at each of
    # the 13 call sites (the forwarder entry in `tests/sentry/cli_text/test_json_command_names.py`).
    # The body is the descriptor's stored text, rendered once for both modes; a bare `LayoutError`
    # shows its closed class label and keeps its code in the separate member.
    if state.mode is not OutputMode.quiet:
        emit_error(state, command, text_of(failure), code=failure.code)
    raise typer.Exit(code=EXIT_INPUT)


def pipeline_label(yaml: Path, project: Project | None = None) -> str:
    """The `pipeline` label a run puts on its records and `library list --pipeline` matches: the
    YAML's path relative to its project root (absolute outside one). The one resolver of it.

    `project` is the already-found project (a `PipelineRef` carries one), else the walk from the
    YAML's folder. Raises `LayoutError`: a library command ends in a usage error with its code,
    and a run records it as a failed store (a record is lost, the run is not).
    """
    found = project or find_project(yaml.resolve().parent, None)
    return project_relative_posix(found.root, yaml)


# What loading a pipeline raises. ImportError, ValueError and SyntaxError come from an engine
# that cannot be imported (the loader and the path fields are the engine's).
_UNLOADABLE = (ConfigFileError, OSError, ImportError, ValueError, SyntaxError)
# Listing a loaded pipeline's sources also raises ValueError for a path with a NUL byte or a lone
# surrogate, and RuntimeError for a symlink loop.
_UNLISTABLE = (*_UNLOADABLE, RuntimeError)


def _sources_of(pipeline: Path) -> tuple[tuple[Label, Path], ...] | None:
    """The local file sources of one pipeline, or None when they cannot be listed.

    A pipeline that does not load has none to hold: a command that loads it then refuses it and
    writes nothing, and `ci check` reports on it."""
    try:
        config = load_config_mapping(pipeline)
    except _UNLOADABLE:
        return ()
    try:
        return source_inputs(config, pipeline.parent)
    except _UNLISTABLE:
        return None


def refuse_output_on_input(
    output: Path | None,
    *inputs: tuple[Label, Path | None],
    pipelines: tuple[Path | None, ...] = (),
    flag: Phrase = Phrase.OUTPUT,
) -> None:
    """Raise `layout.output_path_is_source` when `output` is one of `inputs`, one of `pipelines`
    or a source of one of them, or when it exists and a pipeline's sources cannot be listed.

    `flag` names the output. A missing output or input (None) is skipped."""
    if output is None:
        return
    held = [(label, path) for label, path in inputs if path is not None]
    unlisted = False
    for pipeline in pipelines:
        if pipeline is None:
            continue
        sources = _sources_of(pipeline)
        unlisted = unlisted or sources is None
        held += [(Phrase.PIPELINE_FILE, pipeline), *(sources or ())]
    written = RunOutput(flag, OutputKind.TARGET, output)
    found = output_over_source((written,), tuple(held))
    if found is None and unlisted and output.exists():
        found = (flag, Phrase.UNCHECKED)
    if found is not None:
        raise InputPathRefusal(OUTPUT_PATH_IS_SOURCE.error(output=found[0], source=found[1]))


# The first pages of a SQLite file hold its schema, so the token vault's table name is there.
_SNIFF_BYTES = 64 * 1024


def export_target_problem(out: Path, library_root: Path) -> LayoutError | None:
    """Why `library export` must not write `out`, beyond the library's own folders (`_fs` holds
    those): a vault, or a file of the project of the current folder or of `out`. An ordinary
    file passes. Raises like `refuse_output_on_input` for a protected file."""
    if _is_vault(out):
        return OUTPUT_PATH_IS_SOURCE.error(output=Phrase.OUTPUT, source=Phrase.VAULT_FILE)
    held = [library_root / GITIGNORE_NAME]
    pipelines: list[Path] = []
    try:
        folder = out.absolute().parent
        while not folder.is_dir() and folder != folder.parent:
            folder = folder.parent
        for start in dict.fromkeys((Path.cwd().resolve(), folder.resolve())):
            project = find_project(start, None)
            if not project.implicit:
                held += [project.marker, *project_out_folder(project.root).glob("*/LATEST")]
                pipelines += [entry.yaml for entry in list_pipelines(project)]
    except LayoutError as exc:
        return exc
    inputs = ((Phrase.PROJECT_FILE, path) for path in held)
    refuse_output_on_input(out, *inputs, pipelines=tuple(pipelines))
    return None


def _is_vault(path: Path) -> bool:
    """A vault by its content, wherever it is: the engine's header, or the token vault's table."""
    try:
        if not path.is_file():
            return False
        with path.open("rb") as handle:
            head = handle.read(_SNIFF_BYTES)
    except (OSError, ValueError):
        return False
    token_vault = head.startswith(b"SQLite format 3\x00") and b"token_map" in head
    return token_vault or head.startswith(b"DCYVAULT")
