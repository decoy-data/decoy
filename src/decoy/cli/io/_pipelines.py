"""The one parser and resolver of a pipeline argument: a path, or a name under `pipelines/`.

`parse_pipeline_token` is the Typer callback every pipeline parameter uses (the sentry in
`tests/sentry/io_policy/test_pipeline_argument.py` walks the app and holds the line). It only
classifies the token, so a path-shaped token that does not exist still fails as a Click usage
error (exit 2) as before. `resolve_pipeline` runs first in each command body, after output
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, overload

import typer

from decoy._config_file import PIPELINE_SUFFIXES
from decoy.cli.completers import pipeline_names
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.cli.io._layout import (
    is_valid_name,
    pipeline_folder,
    project_out_folder,
    project_relative_posix,
    same_path,
)
from decoy.cli.io._layout_errors import (
    LATEST_INVALID,
    PIPELINE_NAME_INVALID,
    PIPELINE_UNKNOWN,
    PROJECT_MISMATCH,
    PROJECT_NOT_FOUND,
    LayoutError,
    LayoutWarning,
    Phrase,
    RawPath,
)
from decoy.cli.io._member_file import PIPELINE_FILES, PIPELINES_DIR, member_file
from decoy.cli.io._pointer import read_latest
from decoy.cli.io._project import Project, find_project
from decoy.cli.io._run_id import is_run_id
from decoy.ui.output import OutputMode, OutputState, emit_json
from decoy.ui.theme import error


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
    return Path(raw) if raw.strip() else None


def _select(flag: Path | None) -> Path | None:
    return flag if flag is not None else _env_project()


def explicit_project(ctx: typer.Context | None) -> Path | None:
    """The project named outside the pipeline path: `--project`, else a non-empty `DECOY_PROJECT`.

    None means "walk from the current folder". `find_project` takes this as its `explicit`.
    """
    return _select(project_flag(ctx))


def looks_like_path(raw: str) -> bool:
    """True for a token with a separator, a pipeline-file suffix, or `-`: a path, not a name."""
    return raw == "-" or "/" in raw or "\\" in raw or raw.lower().endswith(PIPELINE_SUFFIXES)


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


def _require_readable_file(raw: str) -> None:
    """Click's `exists`, `dir_okay=False` and `readable` checks, kept for every path token."""
    path = Path(raw)
    if not path.exists():
        reason = "does not exist"
    elif path.is_dir():
        reason = "is a directory"
    elif not os.access(path, os.R_OK):
        reason = "is not readable"
    else:
        return
    raise typer.BadParameter(f"File '{raw}' {reason}.")


def parse_pipeline_token(ctx: typer.Context, value: str | None) -> PipelineToken | None:
    """Classify a pipeline argument. The declared parameter type stays `str`.

    An existing file is a path, even one named like a pipeline. A token with a separator or a
    pipeline-file suffix (`.yaml`, `.yml`, `.decoy`) is a path and must exist (exit 2). Anything else is a name.
    """
    if value is None:
        return None
    flag = project_flag(ctx)
    kind = token_kind(value)
    if kind == "path":
        _require_readable_file(value)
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
        raise PROJECT_MISMATCH.error(path=RawPath(token.raw), actual=walked.root, given=given.root)
    return PipelineRef(yaml, given, None, "path")


def _planned_member(project: Project, name: str, planned: Path | None) -> Path | None:
    """`planned` when it is a member file `pipelines/<name>/` of this project will hold, else None."""
    if planned is None or planned.name not in PIPELINE_FILES:
        return None
    folder = project.root / PIPELINES_DIR / name
    return planned if planned.resolve().parent == folder.resolve() else None


def _by_name(token: PipelineToken, planned: Path | None = None) -> PipelineRef:
    name = token.raw
    if not is_valid_name(name):
        raise PIPELINE_NAME_INVALID.error(name=name)
    project = find_project(None, _select(token.project_flag))
    if project.implicit:
        raise PROJECT_NOT_FOUND.error(where=Phrase.CURRENT_FOLDER)
    if member_file(project.root, name) is None and _planned_member(project, name, planned) is None:
        names = [entry.name for entry in list_pipelines(project)]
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
        raise PROJECT_MISMATCH.error(
            path=yaml.relative_to(project.root), actual=walked.root, given=project.root
        )


def member_ref(project: Project, name: str, planned: Path | None = None) -> PipelineRef:
    """The `PipelineRef` of a listed member, after the check that no nested marker moves it.

    That is refused for a name given on the command line and for one picked from
    `list_pipelines` alike. `planned` is a member file `init` is about to write; an existing
    file still wins over it.
    """
    yaml = member_file(project.root, name) or _planned_member(project, name, planned)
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
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": command,
                "status": "error",
                "config": parsed.raw,
                "code": failure.code,
                "error": failure.message,
            },
        )
    elif state.mode is not OutputMode.quiet:
        state.err_console.print(error("error:"), failure.message, markup=False)
    raise typer.Exit(code=EXIT_USAGE)


def pipeline_label(yaml: Path, project: Project | None = None) -> str:
    """The `pipeline` label a run puts on its records and `library list --pipeline` matches: the
    YAML's path relative to its project root (absolute outside one). The one resolver of it.

    `project` is the already-found project (a `PipelineRef` carries one), else the walk from the
    YAML's folder. Raises `LayoutError`: a library command ends in a usage error with its code,
    and a run records it as a failed store (a record is lost, the run is not).
    """
    found = project or find_project(yaml.resolve().parent, None)
    return project_relative_posix(found.root, yaml)
