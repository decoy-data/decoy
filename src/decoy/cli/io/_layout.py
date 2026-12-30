"""Run folders under `<project>/out/<name>/<run-id>/`: the run-id rule and path placement.

`RunLayout` is the one builder of output paths: it opens the run folder, places each declared
target and quarantine path inside it, and moves `LATEST` and `current` after a clean run. One place owns what
a run id looks like (`is_run_id`), how a file is matched to the run folder that holds it
(`owning_run`), and how a declared relative path is placed inside a run folder (`placed_path`).
Writers and readers both go through these.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Literal, TypeGuard

from decoy._atomic import (
    AtomicWriteError,
    WriteMode,
    write_atomic,
    write_local_target,
)
from decoy._display import Loc
from decoy._private_file import PRIVATE_EXISTS, PrivateFileError, create_private_directory
from decoy.cli.io._layout_errors import (
    GITIGNORE_WRITE_FAILED,
    OUTPUT_PATH_ESCAPES,
    PATH_TOO_LONG,
    PIPELINE_NAME_COLLISION,
    LayoutWarning,
    Phrase,
    RawPath,
    claim_file,
)
from decoy.cli.io._member_file import (
    PipelineName,
    name_pipeline,
    read_claim,
    same_member_claim,
)
from decoy.cli.io._pointer import latest_shown, swap_latest
from decoy.cli.io._project import layout_files
from decoy.cli.io._run_id import is_run_id
from decoy.safe_url import remote_location

if TYPE_CHECKING:
    from decoy import operands
    from decoy.cli.io._project import Project
    from decoy.operands import Owned, PublicLocation

MAX_RUN_ID_LENGTH = 55
WINDOWS_PATH_LIMIT = 259
_URL_PATH = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")


@dataclass(frozen=True)
class RunFolder:
    """A run folder `<root>/out/<name>/<run-id>/`, fully resolved."""

    path: Path
    run_id: str


def same_path(a: Path, b: Path) -> bool:
    """True when both paths name one file: by identity when both exist, else by resolved text.

    Identity, not spelling, so a case-insensitive filesystem or a second path to the same
    directory does not split one file in two. Unresolvable paths (a loop, an I/O error) are
    never the same.
    """
    try:
        return os.path.samefile(a, b)
    except OSError:
        pass
    try:
        return a.resolve() == b.resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def owning_run(path: Path, root: Path, name: str) -> RunFolder | None:
    """The run folder of pipeline `name` in project `root` that holds `path`, else None.

    `path` is resolved first, so a `current` link is followed and a link that leaves the run
    folder is judged by where it lands. A run folder is found by identity: the ancestor of
    the file whose parent is the pipeline folder. The run folder itself holds no file and
    gives None. An unresolvable path gives None.
    """
    try:
        base = (root / "out" / name).resolve()
        resolved = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    for ancestor in resolved.parents:
        if _same_dir(ancestor.parent, base):
            if not is_run_id(ancestor.name):
                return None
            return RunFolder(base / ancestor.name, ancestor.name)
    return None


SideKind = Literal["unmasked", "detokenized", "snapshot", "post_scan"]
_SIDE_SUFFIX: dict[str, str] = {
    "unmasked": ".unmasked.csv",
    "detokenized": ".detokenized.csv",
    "snapshot": ".snapshot.json",
    "post_scan": ".post-scan.json",
}


def side_file_name(kind: SideKind, stem: str, *, parquet: bool = False) -> str:
    """The default side-file name for a stem, the one place a suffix joins it. `parquet` picks
    the Parquet form of a detokenized file; no other kind has one."""
    suffix = ".detokenized.parquet" if parquet and kind == "detokenized" else _SIDE_SUFFIX[kind]
    return f"{stem}{suffix}"


def side_file_default(kind: SideKind, input_path: Path, *, parquet: bool = False) -> Path:
    """The default side file beside its input; `current` is resolved first. Unknown kind: `KeyError`."""
    real, plain = input_path.parent.resolve(), Path(os.path.abspath(input_path.parent))
    beside = input_path if real == plain else real / input_path.name
    return beside.with_name(side_file_name(kind, beside.stem, parquet=parquet))


def placed_path(run: RunFolder, raw: str) -> Path | None:
    """`raw` placed inside `run` and resolved, or None when it does not stay inside.

    The rule is `contained_path` with the run folder as the base.
    """
    return contained_path(run.path, raw)


def contained_path(base: Path, raw: str) -> Path | None:
    """`raw`, a relative path written with "/", placed under `base` and resolved; None when
    it does not stay inside. The one parser of stored and declared relative paths.

    Refused: any backslash (a stored or declared path uses "/" only, so it means the same on
    every OS), an anchor or drive (`/x`, `C:x`, `//host/share/x`), a trailing separator (a
    directory, not a file), a `..` that climbs above `base` at any step (even to come back
    in), and a result that lands outside `base` through an existing symlink. Containment is
    by file identity, so another spelling of `base` still counts. The result is resolved, so
    it compares with a resolved input path. A path that cannot be resolved gives None.
    """
    if not names_a_file_inside(raw):
        return None
    try:
        resolved = Path(os.path.normpath(base / raw)).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if any(_same_dir(ancestor, base) for ancestor in resolved.parents):
        return resolved
    return None


def names_a_file_inside(raw: str) -> bool:
    """The lexical half of `contained_path`: True when `raw` names a file below its base.

    Reads only the text, so the gate can run it before any folder exists.
    """
    if not raw or "\x00" in raw or "\\" in raw or raw.endswith("/"):
        return False
    for style in (PurePosixPath, PureWindowsPath):
        pure = style(raw)
        if pure.anchor or pure.drive:
            return False
    depth = 0
    for part in PurePosixPath(raw).parts:
        if part == "..":
            depth -= 1
            if depth < 0:
                return False
        elif part != ".":
            depth += 1
    return depth > 0


def _on_windows() -> bool:
    return os.name == "nt"


def _inside(child: Path, parent: Path) -> bool:
    return any(_same_dir(ancestor, parent) for ancestor in (child, *child.parents))


def _utf16_units(text: str) -> int:
    # Windows measures paths in UTF-16 units: a character past U+FFFF counts twice.
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def check_path_budget(name_dir: Path, rel: str, *, run_folder: bool = True) -> None:
    """Refuse on Windows a placed path that can pass 259 characters with the longest run id.

    `name_dir` is `<root>/out/<name>`; the run id is counted at its maximum length so a path
    that fits today does not fail on a run-id clash later. POSIX has no such limit here.
    `run_folder=False` is a fixed `--out-dir`: `name_dir` is that folder and no run id follows.
    Raises `LayoutError`.
    """
    if not _on_windows():
        return
    run_id = MAX_RUN_ID_LENGTH + 1 if run_folder else 0
    length = _utf16_units(str(name_dir)) + 1 + run_id + _utf16_units(rel)
    if length > WINDOWS_PATH_LIMIT:
        raise PATH_TOO_LONG.error(length=length, limit=WINDOWS_PATH_LIMIT)


# --- the out/ folder ---------------------------------------------------------------------


def prepare_out(root: Path) -> tuple[Path, tuple[LayoutWarning, ...]]:
    """`<root>/out/` made, kept inside the project, with its `.gitignore` holding `*`.

    Returns the physical folder. An `out` that is a link leaving the project is refused. A
    `.gitignore` that already exists is kept; one that cannot be written is a warning.
    Raises `LayoutError`, or `OSError` when `out/` cannot be made.
    """
    out = root / "out"
    out.mkdir(mode=0o700, exist_ok=True)  # an existing folder keeps its mode
    physical = out.resolve()
    if not _inside(physical, root.resolve()) or _same_dir(physical, root):
        raise OUTPUT_PATH_ESCAPES.error(path=out, base=root)
    target = physical / layout_files("").gitignore
    failed = False
    try:
        write_local_target(target, b"*\n", WriteMode.CREATE_ONCE)
    except AtomicWriteError:
        failed = True
    if failed:
        return physical, (GITIGNORE_WRITE_FAILED.warning(path=target),)
    return physical, ()


def pipeline_name_for(root: Path, yaml: Path, declared: object) -> PipelineName:
    """The name a pipeline YAML runs under (plan 3.5), checking claims read-only. Raises
    `LayoutError`; the rule itself is `_member_file.name_pipeline`."""
    return name_pipeline(root, project_out_folder(root), yaml, declared)


def project_out_folder(root: Path) -> Path:
    """`<root>/out/` as a path only: nothing is made, read or resolved."""
    return root / "out"


def pipeline_folder(root: Path, name: str) -> Path:
    """`<root>/out/<name>/` as a path only: nothing is made, read or resolved."""
    return project_out_folder(root) / name


def name_dir(out: Path, name: str) -> Path:
    """`out/<name>/` made and kept inside the physical `out/`. Raises `LayoutError`."""
    folder = out / name
    folder.mkdir(mode=0o700, exist_ok=True)
    physical = folder.resolve()
    if not _inside(physical, out) or _same_dir(physical, out):
        raise OUTPUT_PATH_ESCAPES.error(path=folder, base=out)
    return physical


def write_claim(folder: Path, yaml_rel: str) -> str | None:
    """Make sure `<folder>/PIPELINE` names `yaml_rel`; return the other YAML if it names one.

    The first run creates the claim with a hard-linked, fully written temp (`CREATE_ONCE`), so a
    reader never sees an empty claim and two racing first runs leave one winner, which the loser
    reads and compares. Raises `AtomicWriteError` (a mount without hard links is one).
    """
    created = write_atomic(
        folder, layout_files("").claim, f"{yaml_rel}\n".encode(), WriteMode.CREATE_ONCE
    )
    if created:
        return None
    existing = read_claim(folder.parent, folder.name)
    return None if existing and same_member_claim(existing, yaml_rel) else (existing or "")


# --- run ids and run folders -------------------------------------------------------------


def new_run_id(started: datetime, invocation_id: str, extra_blocks: int = 0) -> str:
    """`<UTC YYYYMMDDTHHMMSSffffffZ>-<8 hex of the invocation id>`, plus 4 hex per clash.

    `invocation_id` is a UUID in any spelling; at most six extra blocks (all 32 digits).
    """
    stamp = started.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    digits = uuid.UUID(invocation_id).hex
    return f"{stamp}-{digits[: 8 + 4 * extra_blocks]}"


def create_run_folder(folder: Path, started: datetime, invocation_id: str) -> RunFolder:
    """Make `<folder>/<run-id>/` owner-only, taking 4 more id digits on each clash.

    `folder` is the physical `out/<name>/`. The directory is made by the private-directory
    helper (exclusive create, 0700), so an existing run folder is never reused. Raises
    `PrivateFileError`; running out of digits is `private_exists`.
    """
    for blocks in range(7):
        run_id = new_run_id(started, invocation_id, blocks)
        try:
            create_private_directory(folder / run_id)
        except PrivateFileError as exc:
            if exc.code != PRIVATE_EXISTS:
                raise
            continue
        return RunFolder(folder / run_id, run_id)
    raise PrivateFileError(PRIVATE_EXISTS)


# --- the run layout ----------------------------------------------------------------------


def mint_invocation_id() -> str:
    """A new invocation id (UUID4 text). Called once per command, at its entry.

    The run folder name, the evidence `run_id` and later run records all carry this one value.
    """
    return str(uuid.uuid4())


def target_parent_writable(path: Path) -> bool:
    """True when `path` has an existing, writable directory ancestor.

    `os.access` checks the process's effective access. On Windows it does not evaluate ACLs,
    so this remains an advisory preflight check rather than a write guarantee.
    """
    ancestor = next((parent for parent in path.parents if parent.exists()), None)
    return ancestor is not None and ancestor.is_dir() and os.access(ancestor, os.W_OK | os.X_OK)


class RunLayout:
    """Where one command writes its files: a run folder, or a fixed base folder.

    `RunLayout.open` makes `out/<name>/<run-id>/` (claim, `.gitignore`, private folder) and
    `RunLayout.fixed(base)` places relative paths against `base` as the pre-layout code did
    (`demo`, `mask()`): no claim, no run id, no `LATEST` or `current`. `RunLayout.out_dir`
    is `--out-dir`: a fixed folder that relative paths must stay inside. `place_target` and
    `place_quarantine` are the only way a command turns a declared path into a file path.
    """

    private_tables: bool = False  # a sample's scratch folder: tables are written 0600

    def __init__(
        self,
        base: Path,
        *,
        run: RunFolder | None = None,
        pipeline_dir: Path | None = None,
        warnings: tuple[LayoutWarning, ...] = (),
        project: Project | None = None,
        pipeline: PipelineName | None = None,
        contained: bool = False,
        given_as: str = "path",
        only_member: bool = False,
    ) -> None:
        self._base = base
        self._run = run
        self._pipeline_dir = pipeline_dir
        self._project = project
        self._pipeline = pipeline
        self._contained = contained
        self._given_as = given_as
        self._only_member = only_member
        self._on_abandon: Callable[[], None] | None = None
        # The root each placed file sat under, recorded where the path is chosen (`place_target`)
        # so a published file is located by that choice and never guessed from its path later.
        self._roots: dict[str, str] = {}
        # The declared target tables, each marked source-owned where the config's keys are read.
        self._tables: dict[str, Owned | int] = {}
        self.warnings = warnings

    @classmethod
    def fixed(cls, base: Path) -> RunLayout:
        """A layout with no run folder: relative paths resolve against `base`."""
        return cls(base)

    @classmethod
    def out_dir(cls, folder: Path, *, create: bool = False) -> RunLayout:
        """`--out-dir DIR` (plan 3.6): `DIR` stands in for the run folder.

        A relative `DIR` is taken from the current folder. Only its shape is checked here: it
        must be a directory (or a link to one), or be missing with an existing parent. A missing
        `DIR` is made owner-only by `place_target`, after the gate, for the first relative
        output; an existing one is used as it is and its files are overwritten. No claim, run
        id, `LATEST` or `.gitignore`. A relative target must stay inside `DIR`, through
        existing links too. `create=True` (the first relative placement) makes a missing `DIR`.
        Raises `NotADirectoryError` for an unusable shape, or `PrivateFileError`.
        """
        base = Path(os.path.abspath(folder))
        if not (base.is_dir() if os.path.lexists(base) else base.parent.is_dir()):
            raise NotADirectoryError
        if create and not base.exists():
            create_private_directory(base)
        return cls(base, contained=True)

    @classmethod
    def open(
        cls,
        root: Path,
        name: PipelineName,
        invocation_id: str,
        started: datetime | None = None,
        *,
        project: Project | None = None,
        given_as: str = "path",
        only_member: bool = False,
    ) -> RunLayout:
        """Make the run folder for pipeline `name` in project `root` (plan 3.6).

        Runs after the gate passes and before the first write: `out/` and its `.gitignore`,
        the claim, then `out/<name>/<run-id>/` (0700). A claim naming another YAML is a
        collision. `project` is what `find_project` returned, kept for `describe`. Raises
        `LayoutError`, `AtomicWriteError` or `PrivateFileError`.
        """
        from decoy.cli.io._project import Project

        out, warnings = prepare_out(root)
        folder = name_dir(out, name.name)
        other = write_claim(folder, name.yaml_rel)
        if other is not None:
            raise PIPELINE_NAME_COLLISION.error(
                name=name.name,
                other=RawPath(other) if other else Phrase.UNREADABLE_CLAIM,
                claim=claim_file(name.name),
            )
        run = create_run_folder(folder, started or datetime.now(timezone.utc), invocation_id)
        return cls(
            root,
            run=run,
            pipeline_dir=folder,
            warnings=warnings,
            project=project or Project(root=root),
            pipeline=name,
            given_as=given_as,
            only_member=only_member,
        )

    @property
    def run(self) -> RunFolder | None:
        """The run folder, or None for a fixed layout."""
        return self._run

    @property
    def base(self) -> Path:
        """The folder relative paths resolve against: the run folder, or the fixed base."""
        return self._run.path if self._run is not None else self._base

    @property
    def pipeline_dir(self) -> Path | None:
        """`out/<name>/`, where `LATEST` lives; None for a layout with no run folder."""
        return self._pipeline_dir

    @property
    def contained_base(self) -> Path | None:
        """The `--out-dir` folder that stands in for the run folder; None for any other layout."""
        return self._base if self._contained else None

    def on_abandon(self, callback: Callable[[], None]) -> None:
        """Register what `abandon` also does: the delivery sink's abort (it holds the stages)."""
        self._on_abandon = callback

    def place_target(self, raw: str) -> Path:
        """The file path for a declared target path.

        Absolute paths stay. In a run folder a relative path lands inside it and must name a
        file (`layout.output_path_escapes` otherwise). A fixed layout resolves it against its
        base. Raises `LayoutError`. The root the file was placed under is kept for `locate`.
        """
        from decoy.cli._sources import resolve_path

        if is_absolute_local(raw) or (self._run is None and not self._contained):
            placed = resolve_path(raw, self._base)  # the one writer-side resolve_path site
        else:
            placed = self._place(raw)
        if is_absolute_local(raw):
            root = "declared_target"
        elif self._run is not None:
            root = "run_folder"
        else:
            root = "out_dir" if self._contained else "config_dir"
        self._roots[str(Path(placed).absolute())] = root
        return placed

    def locate(self, table: str, path: Path) -> PublicLocation:
        """The lookup of a published target file that `place_target` placed (a failed run shows
        this instead of the path). Raises `KeyError` for a path no placement chose."""
        from decoy import operands

        return operands.target(self._tables[table], self.root_of(path))

    def declare_tables(self, targets: Mapping[str, object]) -> None:
        """Mark the declared target tables (the keys of the validated `targets` mapping) as
        source-owned words, so `locate` takes each table from this registry and never from a
        caller's own text."""
        from decoy import operands
        from decoy._safe_slots import name_refused

        self._tables.update({str(name): operands.owned(str(name)) for name in targets})
        # A key the display rule refuses is found by its position in `targets` instead.
        self._tables.update({str(n): i for i, n in enumerate(targets) if name_refused(str(n))})

    def root_of(self, path: Path) -> str:
        """The root `place_target` put `path` under: `run_folder`, `out_dir`, `config_dir` or
        `declared_target`."""
        found = self._roots.get(str(Path(path).absolute()))
        if found is not None:
            return found
        # A stage that follows a final link names the link's target: the same file by identity.
        for placed, root in self._roots.items():
            if same_path(Path(placed), path):
                return root
        raise KeyError(path)

    def _place(self, raw: str) -> Path:
        if self._run is None and not self._base.exists():
            RunLayout.out_dir(self._base, create=True)
        if self._pipeline_dir is not None:
            check_path_budget(self._pipeline_dir, raw)
        run = self._run
        placed = placed_path(run, raw) if run is not None else contained_path(self._base, raw)
        if placed is None:
            raise OUTPUT_PATH_ESCAPES.error(path=RawPath(raw), base=self.base)
        return placed

    def place_quarantine(self, config_dict: dict) -> str | None:
        """The `run_pipeline(quarantine_path=...)` value: the placed quarantine file, when on.

        None unless quarantine is enabled and names an output path; the engine then keeps its
        own rule. The engine applies the path after it hashes the config, so the plan hash
        matches the path as declared and the caller's dict is never edited.
        """
        if not quarantine_enabled(config_dict):
            return None
        raw = config_dict["quarantine"].get("output_path")
        if not isinstance(raw, str):
            return None
        return str(self.place_target(raw))

    def commit_latest(self) -> tuple[LayoutWarning, ...]:
        """Point `LATEST` and `current` at this run, after a clean (exit 0) run.

        When `LATEST` already names a later run id it stays, with a warning. A failure here never
        changes the run's outcome: it is returned as a warning (`io/_pointer.py` owns the rules).
        """
        if self._run is None or self._pipeline_dir is None:
            return ()
        return swap_latest(self._pipeline_dir, self._run.run_id)

    def scope(self) -> operands.RunScope | None:
        """The facts that locate this run's folder, or None for a layout with no run folder.

        The project and the pipeline folder were chosen where the layout opened (`find_project`,
        `name_pipeline`); this only reads those choices. A declared name is the config's own word
        unless the user typed the same word as an operand, which the operand record decides.
        """
        from decoy import operands

        if self._run is None or self._project is None or self._pipeline is None:
            return None
        branch = self._pipeline.branch
        if branch == "member":
            if self._only_member:
                branch = "member_only"
            else:
                branch = "member_name" if self._given_as == "name" else "member_path"
        # `member_only` always carries the member discovery picked: it finds the run folder.
        carried = branch == "member_only" or (
            branch == "declared" and not operands.matches(self._pipeline.name)
        )
        return operands.run_scope(
            self._pipeline_dir or pipeline_folder(self._project.root, self._pipeline.name),
            self._project.origin,
            self._project.start,
            branch,
            operands.owned(self._pipeline.name) if carried else None,
            operands.owned(self._run.run_id),
        )

    def output_dir(self) -> Path | None:
        """The folder this run writes relative paths into: the run folder or `--out-dir`.

        None for a plain fixed layout (only absolute targets, `demo`, `mask()`), and None
        once `abandon` has removed an empty run folder, so no output names a folder that is gone.
        """
        if self._run is None and not self._contained:
            return None
        folder = self.base
        return folder.resolve() if folder.is_dir() else None

    def describe(self, given_as: str = "path") -> dict[str, object]:
        """The run `--json` members of plan 7.6 that come from the layout, every path absolute.

        `output_dir` is not one of them: it follows the publication ledger (plan 3.6.1 C).
        `project` is `{root, implicit, skipped}` and `pipeline` is `{name, yaml, given_as}`;
        both are None when no run folder was opened (only absolute targets, or `--out-dir`).
        `given_as` is "name" when the run was started with a pipeline name, else "path".
        """
        project = pipeline = None
        if self._project is not None:
            project = {
                "root": str(self._project.root.resolve()),
                "implicit": self._project.implicit,
                "skipped": [str(p.resolve()) for p in self._project.skipped],
            }
        if self._pipeline is not None:
            yaml = self._project.root.resolve() if self._project is not None else Path.cwd()
            pipeline = {
                "name": self._pipeline.name,
                "yaml": str((yaml / self._pipeline.yaml_rel).resolve()),
                "given_as": given_as,
            }
        return {"project": project, "pipeline": pipeline}

    def summary_facts(self, *, outputs: bool = True) -> list[tuple[str, str]]:
        """The summary lines: project, run folder and the latest pointer.

        A path under the current folder prints relative to it, any other path absolute. With
        `outputs` false the run folder and the pointer are left out (an unconfirmed delivery).
        """
        facts: list[tuple[str, str]] = []
        if self._project is not None:
            facts.append(("Project", shown_path(self._project.root.resolve())))
        if not outputs:
            return facts
        folder = self.output_dir()
        if folder is not None:
            facts.append(
                ("Run folder" if self._run is not None else "Output folder", shown_path(folder))
            )
        if self._pipeline_dir is not None:
            own = None if self._run is None else self._run.run_id
            facts.append(("Latest", shown_path(latest_shown(self._pipeline_dir, own))))
        return facts

    def abandon(self) -> None:
        """Remove the run folder when it holds no file (a run that failed before any write).

        Empty sub-folders a nested target made are removed first, deepest first; `rmdir`
        removes only empty folders, so a written file keeps the folder and its parents.
        """
        if self._on_abandon is not None:
            self._on_abandon()
        if self._run is None:
            return
        for current, _dirs, _files in os.walk(self._run.path, topdown=False):
            try:
                os.rmdir(current)
            except OSError:
                pass


def shown_path(path: Path) -> str:
    """`path` for human output: relative to the current folder when under it, else absolute."""
    try:
        here = Path.cwd().resolve()
    except (OSError, RuntimeError):
        return str(path)
    try:
        return str(path.relative_to(here))
    except ValueError:
        return str(path)


def is_uri(raw: str) -> bool:
    """True when `raw` is a URL: a scheme and `://` start at offset zero. The one URL test.

    URL-like text later in a relative path (`dir/s3://part`) is local. `decoy init` checks its
    raw source strings with this before any `Path` is built.
    """
    if _URL_PATH.match(raw) is not None:
        return True
    # A scheme-relative `//user:pw@host/x` carries credentials like a URL; `//host/share` is local.
    return raw.startswith("//") and remote_location(raw) is not None


def is_placed_relative(raw: object) -> bool:
    """True when `raw` is a local path that placement resolves below its output folder.

    Empty strings count so the layout gate can refuse them.
    """
    return isinstance(raw, str) and not is_absolute_local(raw) and not is_uri(raw)


def is_absolute_local(raw: object) -> TypeGuard[str]:
    """True when `raw` is a path that placement leaves where it is.

    `pathlib` decides, as in `place_target`. `os.path.isabs` disagrees with it on Windows for a
    rooted path with no drive (`\\x`, `/x`) and differs between Python versions.
    """
    return isinstance(raw, str) and Path(raw).is_absolute()


def quarantine_enabled(cfg: object) -> bool:
    """True when `cfg` has a `quarantine` block with a truthy `enabled`.

    The one reader of this fact. The engine's schema check owns the value's type, so a
    non-bool `enabled` is judged by truthiness here, as it always was.
    """
    block = cfg.get("quarantine") if isinstance(cfg, dict) else None
    return isinstance(block, dict) and bool(block.get("enabled"))


def declared_file_path(entry: object) -> str | None:
    """The path of a local file target entry, or None when the entry is not one.

    A missing or null `type` counts as `file`; a non-string path yields nothing. The one reader
    of that rule, shared by the resident writer, placement and the streaming sink, so a table
    has one destination for writing, placement and the alias check.
    """
    if not isinstance(entry, dict) or entry.get("type", "file") not in ("file", None):
        return None
    path = entry.get("path")
    return path if isinstance(path, str) else None


def relative_outputs(config_dict: dict) -> list[tuple[Loc, str]]:
    """Enumerate every string path the local target writers can place.

    The predicate `is_placed_relative` decides which entries receive relative placement.
    Keeping absolute paths and URLs in this one enumeration lets the gate distinguish them
    without a second target walk. An empty path is retained so the gate refuses it.
    """
    found: list[tuple[Loc, object]] = []
    targets = config_dict.get("targets")
    if isinstance(targets, dict):
        found.extend(
            (Loc.of("targets", str(table), "path"), declared_file_path(entry))
            for table, entry in targets.items()
        )
    if quarantine_enabled(config_dict):
        found.append(
            (Loc.of("quarantine", "output_path"), config_dict["quarantine"].get("output_path"))
        )
    return [(location, raw) for location, raw in found if isinstance(raw, str)]


def has_placed_output(config_dict: dict) -> bool:
    """True when the config has a non-empty relative local output."""
    return any(raw and is_placed_relative(raw) for _location, raw in relative_outputs(config_dict))


def open_run_layout(
    config: Path,
    config_dict: dict,
    invocation_id: str,
    *,
    project: Path | None = None,
    selected: Project | None = None,
    given_as: str = "path",
    only_member: bool = False,
) -> RunLayout:
    """The layout for a pipeline YAML: a run folder when it has a placed output, else fixed.

    The project root is the marker folder above the YAML, or the YAML's folder when none is
    found. Raises `LayoutError`, `AtomicWriteError` or `PrivateFileError`.
    """
    yaml = config.resolve()
    if not has_placed_output(config_dict):
        return RunLayout.fixed(yaml.parent)
    found, name = pipeline_identity(
        yaml, config_dict.get("name"), project, selected=selected, bare=not config.parent.parts
    )
    return RunLayout.open(
        found.root, name, invocation_id, project=found, given_as=given_as, only_member=only_member
    )


def pipeline_identity(
    config: Path,
    declared: object,
    project: Project | Path | None = None,
    *,
    selected: Project | None = None,
    bare: bool = False,
) -> tuple[Project, PipelineName]:
    """The project and run-folder name of a pipeline YAML: the one place both are decided.

    `project` is a found project, a root to read (`--project`), or None to walk up. `selected` is
    the project the command resolved first (a name or `--project`): the walk finds the same root,
    and the project keeps how that choice was made. `bare` is a config given with no folder part,
    so a walk from its folder began at the working folder. Raises `LayoutError`.
    """
    from decoy.cli.io._project import find_project

    walk = project is None or isinstance(project, Path)
    found = find_project(config.resolve().parent, project) if walk else project
    assert found is not None and not isinstance(found, Path)
    if selected is not None:
        found = replace(found, origin=selected.origin, start=selected.start)
    elif bare and walk and project is None and config.resolve().parent == Path.cwd().resolve():
        # `cwd` only when the walk really began at the working folder: a bare link into another
        # folder is walked from that folder, whatever the operand looked like.
        found = replace(found, start="cwd")
    return found, pipeline_name_for(found.root, config.resolve(), declared)
