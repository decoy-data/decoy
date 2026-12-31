"""Where `decoy init` puts a pipeline and which paths it writes into it.

The command maps its arguments here and keeps the file writes itself (the file-sink registry
names `cli/init.py`). This module only decides:

- the argument: an existing file is the source (as before), any other token is a pipeline name;
- the destination: `pipelines/<name>/pipeline.decoy` (`.yaml` for a YAML scaffold) of the
  selected project, a file given with `-o`, or stdout;
- the source path written into the YAML (relative to the YAML's folder when that stays inside
  the project or follows `-o`, else absolute) and the bare target `<stem>.masked.<ext>` that `run`
  places in a run folder.

Nothing here reads or prints a row value.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NoReturn

import typer

from decoy._config_file import PIPELINE_SUFFIXES, is_decoy_path
from decoy._safe_messages import SafeMessageError, text_of
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import (
    PIPELINE_NAME_INVALID,
    PIPELINES_DIR,
    PROJECT_NOT_FOUND,
    LayoutError,
    Phrase,
    check_member_output,
    find_project,
    is_valid_name,
    looks_like_path,
    member_destination,
    member_has_link,
    name_slug,
)
from decoy.cli.project import _init_text
from decoy.cli.project._init_errors import OUTPUT_KIND, OUTPUT_KIND_CONFLICT
from decoy.cli.usage import check_preset_reads_header
from decoy.ui import prompt
from decoy.ui.output import OutputMode, OutputState, emit_error

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# The one table of source file types `init` scaffolds from: suffix to (format, csv delimiter).
SOURCE_SUFFIXES: dict[str, tuple[str, str | None]] = {
    ".csv": ("csv", None),
    ".tsv": ("csv", "\t"),
    ".parquet": ("parquet", None),
    ".pq": ("parquet", None),
}
DATA_SUFFIXES = tuple(SOURCE_SUFFIXES)

# What the scaffold is written as. The values are the member file kinds of `decoy.cli.io`.
ScaffoldKind = Literal["yaml", "decoy"]
_YAML_SUFFIXES = tuple(suffix for suffix in PIPELINE_SUFFIXES if not is_decoy_path(suffix))


class ScaffoldRefused(SafeMessageError):
    """A usage refusal with typed fixed text. `code` is None unless the refusal is an `init.*` one."""

    def __init__(self, message: SafeText, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Argument:
    """What the positional token and `--source` mean. `name` is None until one is known."""

    name: str | None
    source: Path | None


@dataclass(frozen=True)
class Placement:
    """Where the YAML goes: `kind` is `member` (in a project), `file` (`-o FILE`) or `stdout`."""

    kind: str
    yaml: Path | None = None
    name: str | None = None
    root: Path | None = None

    @property
    def is_member(self) -> bool:
        return self.kind == "member"

    @property
    def is_stdout(self) -> bool:
        return self.kind == "stdout"


def split_argument(token: str | None, source: Path | None) -> Argument:
    """Classify the positional token. An existing data file (or a path to one) is the source; anything else is a name.

    A token that names a data file which is not there stays "does not exist", as before, instead
    of becoming a pipeline called `missing.csv`.
    """
    if source is not None and not source.is_file():
        raise ScaffoldRefused(_init_text.source_missing())
    if token is None:
        return Argument(None, source)
    is_data = token.lower().endswith(DATA_SUFFIXES)
    # An extensionless name that happens to match a file is still a name.
    if (Path(token).suffix or looks_like_path(token)) and os.path.isfile(token):
        if source is not None:
            raise ScaffoldRefused(_init_text.source_given_twice())
        return Argument(None, Path(token))
    if is_data:
        raise ScaffoldRefused(_init_text.source_missing())
    return Argument(token, source)


def check_header_flag(
    preset: str | None,
    masking: Collection[str],
    has_header: bool | None,
    given: Sequence[str],
    source: str | None,
) -> None:
    """`check_preset_reads_header`, with the data file that `split_argument` finds. Several tokens
    are all data files, or `init` refuses them."""
    try:
        if len(given) > 1:
            found = Path(given[0]).is_file()
        else:
            token = given[0] if given else None
            found = split_argument(token, Path(source) if source else None).source is not None
    except ScaffoldRefused:
        found = False
    check_preset_reads_header(preset, masking, has_header, found)


def member_placement(root: Path, name: str, kind: ScaffoldKind = "yaml") -> Placement:
    """`pipelines/<name>/pipeline.<kind>` of the project at `root`. Raises `LayoutError`, also
    when the folder already holds a member of the other kind."""
    if not is_valid_name(name):
        raise PIPELINE_NAME_INVALID.error(name=name)
    return Placement("member", member_destination(root, name, kind), name, root)


def scaffold_kind(out: Path | None, yaml_flag: bool) -> tuple[ScaffoldKind, ScaffoldRefused | None]:
    """The kind of scaffold a scan writes, decided once from `-o` and `--yaml`, before any read.

    No `-o` and `-o -` follow the flag (`.decoy` unless `--yaml`). A file name decides by its
    suffix: `.yaml` and `.yml` are YAML, `.decoy` is Decoy, anything else is refused. The refusal
    is returned, not raised, so the caller can report an output that is also an input first.
    """
    if out is None or str(out) == "-":
        return ("yaml" if yaml_flag else "decoy"), None
    if is_decoy_path(out):
        if yaml_flag:
            return "yaml", ScaffoldRefused(_init_text.output_kind_conflict(), OUTPUT_KIND_CONFLICT)
        return "decoy", None
    if str(out).lower().endswith(_YAML_SUFFIXES):
        return "yaml", None
    return "yaml", ScaffoldRefused(_init_text.output_kind(), OUTPUT_KIND)


def _check_member_output(out: Path, explicit: Path | None) -> None:
    """An `-o` that lands on a project member path obeys the member rules. Raises `LayoutError`."""
    anchor = out.resolve().parent
    while not anchor.exists() and anchor != anchor.parent:
        anchor = anchor.parent
    try:
        project = find_project(anchor, explicit)
    except LayoutError:
        return
    if not project.implicit:
        check_member_output(project.root, out)


def place(
    argument: Argument,
    out: Path | None,
    explicit: Path | None,
    *,
    scan_name: bool = False,
    kind: ScaffoldKind = "yaml",
) -> Placement:
    """The destination for `init`. Raises `LayoutError` (from `decoy.cli.io`) or `ScaffoldRefused`, before any prompt.

    `-o` wins and needs no project. Without it the selected project is required: a walk that
    found no marker never makes the folder the user stands in into a project. `scan_name` says
    the member name comes from the first source's stem: a stem that is no valid name (empty
    slug, `CON`) then gives `pipeline`, since the user never typed it. `kind` is the member file
    kind a new member gets.
    """
    if out is not None:
        if str(out) == "-":
            return Placement("stdout")
        _check_member_output(out, explicit)
        return Placement("file", out, argument.name)
    project = find_project(None, explicit)
    if project.implicit:
        raise PROJECT_NOT_FOUND.error(where=Phrase.CURRENT_FOLDER)
    name = argument.name
    if name is None and argument.source is not None:
        name = name_slug(argument.source.stem)
        if scan_name and not is_valid_name(name):
            name = "pipeline"
        if not name:
            raise PIPELINE_NAME_INVALID.error(name=argument.source.stem)
    if name is None:
        return Placement("member", None, None, project.root)
    return member_placement(project.root, name, kind)


def check_folder(destination: Placement) -> None:
    """Refuse a project pipeline that would be written through a link. Makes nothing.

    `pipelines/`, `pipelines/<name>/` and `pipeline.yaml` must not be links (a planted link would
    send the write outside the project), and the folder must resolve inside `pipelines/`.
    Raises `ScaffoldRefused`; the messages carry no OS text.
    """
    root = destination.root if destination.is_member else None
    if root is None or destination.name is None or destination.yaml is None:
        return
    escaped = False
    failed = False
    try:
        linked = member_has_link(root, destination.name)
        escaped = destination.yaml.parent.resolve().parent != (root / PIPELINES_DIR).resolve()
    except OSError:
        failed = True
        linked = False
    if failed:
        raise ScaffoldRefused(_init_text.folder_unchecked())
    if linked or escaped:
        raise ScaffoldRefused(_init_text.folder_linked(destination.name))


def prepare_folder(destination: Placement) -> None:
    """Check the destination, then make the folder the YAML goes in. Raises `ScaffoldRefused`."""
    assert destination.yaml is not None
    check_folder(destination)
    try:
        destination.yaml.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        failed = True
    else:
        failed = False
    if failed:
        raise ScaffoldRefused(_init_text.folder_not_made())


def _relative(source: Path, base: Path) -> str | None:
    try:
        return Path(os.path.relpath(source.resolve(), base.resolve())).as_posix()
    except (OSError, ValueError):
        return None


def source_text(source: Path, destination: Placement) -> str:
    """The source path to write into the YAML.

    `-o FILE`: relative to FILE's folder, so `run` finds it. In a project: relative to the
    pipeline's folder when the source is inside the project, else absolute. Stdout has no
    folder, so the path stays as typed.
    """
    if destination.yaml is None:
        return source.as_posix()
    base = destination.yaml.parent
    if destination.is_member:
        root = destination.root
        inside = root is not None and root.resolve() in source.resolve().parents
        relative = _relative(source, base) if inside else None
    else:
        relative = _relative(source, base)
    return relative if relative is not None else str(source.resolve())


def target_text(source: Path, file_format: str) -> str:
    """The bare target `<stem>.masked.<ext>`; `run` places it in the pipeline's run folder."""
    ext = ".parquet" if file_format == "parquet" else ".csv"
    return f"{source.stem}.masked{ext}"


def _refuse(state: OutputState, failure: LayoutError | ScaffoldRefused) -> NoReturn:
    """Print a placement refusal (a `layout.*` code or fixed text) and exit 1."""
    emit_error(state, "init", text_of(failure), code=failure.code)
    raise typer.Exit(code=EXIT_INPUT)


def resolve_destination(
    state: OutputState,
    token: str | None,
    source: Path | None,
    out: Path | None,
    explicit: Path | None,
    *,
    check_source: Callable[[Path], object] | None,
    scan_name: bool = False,
    kind_of: Callable[[Argument], ScaffoldKind] = lambda _argument: "yaml",
) -> tuple[Argument, Placement]:
    """Settle what `init` writes and where, before anything is read, asked or written.

    `check_source` runs on a named source first (it exits on an unsupported file type). Inside a
    project with nothing to name the pipeline after, the wizard asks for the name; `--json` and
    `--quiet` cannot ask and exit 1. `kind_of` gives the member file kind once the argument is
    known (a scan writes `.decoy` by default, every other path YAML). Exits 1 on any refusal.
    """
    refusal: LayoutError | ScaffoldRefused | None = None
    argument: Argument | None = None
    destination: Placement | None = None
    try:
        argument = split_argument(token, source)
    except ScaffoldRefused as exc:
        refusal = exc
    if refusal is None and argument is not None and argument.source is not None:
        if check_source is not None:
            check_source(argument.source)
    if refusal is None and argument is not None:
        try:
            destination = place(
                argument, out, explicit, scan_name=scan_name, kind=kind_of(argument)
            )
        except (LayoutError, ScaffoldRefused) as exc:
            refusal = exc
    if refusal is not None:
        _refuse(state, refusal)
    assert argument is not None and destination is not None
    if destination.is_member and destination.name is None and destination.root is not None:
        if state.mode is not OutputMode.default:
            emit_error(state, "init", _init_text.name_needed())
            raise typer.Exit(code=EXIT_INPUT)
        try:
            destination = member_placement(
                destination.root, prompt.ask("Pipeline name").strip(), kind_of(argument)
            )
        except LayoutError as exc:
            refusal = exc
        if refusal is not None:
            _refuse(state, refusal)
    # The link rule comes first, before an overwrite prompt, a source read or a fit: every init
    # path (mask scaffold, wizard, generate) passes through here. Folders are made later.
    prepare(state, destination, make=False)
    return argument, destination


def prepare(state: OutputState, destination: Placement, *, make: bool = True) -> None:
    """Check the destination and make its folder, or refuse with fixed text.

    `make=False` only checks: the generate scaffold makes its own folders, inside its rollback.
    """
    problem: ScaffoldRefused | None = None
    try:
        (prepare_folder if make else check_folder)(destination)
    except ScaffoldRefused as exc:
        problem = exc
    if problem is not None:
        _refuse(state, problem)


def placed_members(destination: Placement) -> dict[str, str]:
    """The `--json` members a project pipeline adds: its name and the project root."""
    if destination.is_member and destination.name and destination.root:
        return {"name": destination.name, "project": str(destination.root)}
    return {}


__all__ = [
    "DATA_SUFFIXES",
    "Argument",
    "Placement",
    "ScaffoldKind",
    "ScaffoldRefused",
    "member_placement",
    "place",
    "placed_members",
    "prepare",
    "prepare_folder",
    "resolve_destination",
    "scaffold_kind",
    "source_text",
    "split_argument",
    "target_text",
]
