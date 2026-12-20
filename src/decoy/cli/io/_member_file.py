"""The file names of a project member: `pipelines/<name>/pipeline.yaml` or `pipeline.decoy`.

This leaf owns the member folder, both file names and the rules that go with them: a link is not a
member, and a folder that holds both files is ambiguous (`layout.pipeline_file_ambiguous`) rather
than quietly running one of them. Every module that names a member file goes through here, so a
new file kind is one edit (`tests/sentry/io_policy/project_layout/test_member_file_names.py`).

It also owns the rule that names a pipeline's folder under `out/` (`name_pipeline`; `_layout`
supplies the `out/` path). It reads the member folder first, then a declared name, then the file
stem.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from decoy.cli.io._layout_errors import (
    PIPELINE_FILE_AMBIGUOUS,
    PIPELINE_NAME_COLLISION,
    PIPELINE_NAME_INVALID,
    PIPELINE_NAME_MISMATCH,
    RawPath,
    claim_file,
)
from decoy.cli.io._project import layout_files
from decoy.cli.io._small_file import read_small_bytes

PIPELINES_DIR = "pipelines"
PIPELINE_FILES: tuple[str, str] = ("pipeline.yaml", "pipeline.decoy")
MemberKind = Literal["yaml", "decoy"]
_SLUG_MAX = 56
_SLUG_BAD = re.compile(r"[^A-Za-z0-9_.-]+")
_DASH_RUNS = re.compile(r"-{2,}")
_KINDS: tuple[MemberKind, MemberKind] = ("yaml", "decoy")


def _folder(root: Path, name: str) -> Path:
    return root / PIPELINES_DIR / name


def _present(path: Path) -> bool:
    """A regular file or a link: what counts as a member file being there. A folder does not."""
    return path.is_symlink() or path.is_file()


def present_files(root: Path, name: str) -> list[Path]:
    """The member files of `name` that are there (regular file or link), in `PIPELINE_FILES` order."""
    folder = _folder(root, name)
    return [p for p in (folder / f for f in PIPELINE_FILES) if _present(p)]


def ensure_unambiguous(root: Path, name: str) -> None:
    """Raise `layout.pipeline_file_ambiguous` when `pipelines/<name>/` holds both file kinds.

    The one check behind lookup by name, lookup by path and the naming of a member file.
    """
    if len(present_files(root, name)) > 1:
        raise PIPELINE_FILE_AMBIGUOUS.error(folder=_folder(root, name))


def same_member_claim(claimed: str, yaml_rel: str) -> bool:
    """True when a `PIPELINE` claim and a pipeline path name the same member.

    The claim names a path, but a member is its folder: converting `pipeline.yaml` to
    `pipeline.decoy` and removing the old file must not turn the old claim into a collision.
    """
    if claimed == yaml_rel:
        return True
    old, new = claimed.split("/"), yaml_rel.split("/")
    return (
        len(old) == len(new) == 3
        and old[0] == new[0] == PIPELINES_DIR
        and old[1] == new[1]
        and old[2] in PIPELINE_FILES
        and new[2] in PIPELINE_FILES
    )


def member_path_name(root: Path, yaml_rel: str) -> str | None:
    """The member name of a project-relative path `pipelines/<name>/<member file>`, else None."""
    parts = yaml_rel.split("/")
    if len(parts) == 3 and parts[0] == PIPELINES_DIR and parts[2] in PIPELINE_FILES:
        return parts[1]
    return None


def held_member_path(root: Path, name: str) -> str | None:
    """The project-relative path that holds the name `name` by its `pipelines/<name>/` folder.

    None when no such folder exists. The path names the file there, or `pipeline.yaml` for an
    empty folder.
    """
    if not _folder(root, name).exists():
        return None
    present = present_files(root, name)
    return f"{PIPELINES_DIR}/{name}/{present[0].name if present else PIPELINE_FILES[0]}"


def member_has_link(root: Path, name: str) -> bool:
    """True when `pipelines/`, `pipelines/<name>/` or either member file is a symbolic link.

    The one link rule for a member, shared by lookup and by `decoy init`'s write. May raise
    `OSError` from the filesystem probe.
    """
    folder = _folder(root, name)
    return any(
        p.is_symlink()
        for p in (root / PIPELINES_DIR, folder, *(folder / f for f in PIPELINE_FILES))
    )


def member_file(root: Path, name: str) -> Path | None:
    """The member file of `name` when it is a regular file with no link on the way, else None.

    A linked folder or file would run under the name of its target (run folder, claim, LATEST),
    so a link is not a member. A failed filesystem probe is not a member; link loops stay safe.
    Raises `LayoutError` when the folder holds both file kinds.
    """
    try:
        if member_has_link(root, name):
            return None
        found = [p for p in present_files(root, name) if p.is_file()]
    except OSError:
        return None
    if len(found) > 1:
        raise PIPELINE_FILE_AMBIGUOUS.error(folder=_folder(root, name))
    return found[0] if found else None


def planned_member(root: Path, name: str, planned: Path | None) -> Path | None:
    """`planned` when it is a member file `pipelines/<name>/` of `root` will hold, else None.

    For `decoy init`'s printed run line, before the file is written. It applies the link rule
    of `member_file`, so a path that lookup would refuse as a link is never planned either.
    """
    if planned is None or planned.name not in PIPELINE_FILES:
        return None
    try:
        if member_has_link(root, name):
            return None
    except OSError:
        return None
    return planned if planned.resolve().parent == _folder(root, name).resolve() else None


def member_destination(root: Path, name: str, kind: MemberKind) -> Path:
    """Where a new member of `kind` goes. Raises `LayoutError` when the other kind already exists."""
    folder = _folder(root, name)
    mine, other = (
        folder / PIPELINE_FILES[_KINDS.index(kind)],
        folder / PIPELINE_FILES[1 - _KINDS.index(kind)],
    )
    if _present(other):
        raise PIPELINE_FILE_AMBIGUOUS.error(folder=folder)
    return mine


def check_member_output(root: Path, path: Path) -> None:
    """Refuse a write to a member file path when the other kind is already in the folder.

    For an explicit output (`init -o`, `convert -o`) that lands on `pipelines/<name>/<file>`;
    any other path passes. Raises `LayoutError`.
    """
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return
    name = member_path_name(root, rel)
    if name is not None:
        member_destination(root, name, _KINDS[PIPELINE_FILES.index(path.name)])


def other_member_file(root: Path, path: Path) -> Path | None:
    """The sibling file of the other kind, when `path` is a member of the project at `root`.

    None unless `path` is `pipelines/<name>/<member file>` under `root` with no link on the way
    (the rule `member_file` uses) and the sibling is a regular file.
    """
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        name = member_path_name(root, rel)
        if name is None or member_has_link(root, name) or path.is_symlink():
            return None
    except (OSError, ValueError):
        return None
    other = _folder(root, name) / PIPELINE_FILES[1 - PIPELINE_FILES.index(path.name)]
    return other if other.is_file() else None


def is_valid_name(name: str) -> bool:
    """The engine's pipeline name rule, imported on use: this package loads on every CLI start."""
    from decoy_engine import is_valid_pipeline_name

    return bool(is_valid_pipeline_name(name))


# --- pipeline names and claims -----------------------------------------------------------


@dataclass(frozen=True)
class PipelineName:
    """The folder name `out/<name>/` for a pipeline YAML, and how firm it is.

    A `firm` name (the `pipelines/<dir>/` folder or a declared `name:`) refuses on a clash; a
    derived one takes a path-hash suffix instead. `yaml_rel` is the YAML's path from the project
    root in POSIX form, the text the claim file holds. `branch` is the rule that chose the name:
    `member` (the `pipelines/<dir>/` folder), `declared` (a `name:`), `stem` (the file stem as it
    is) or `hash` (the path-hash fallback). It is kept even when two branches give one spelling,
    because only `declared` is the config's own word; the rest carry the config path.
    """

    name: str
    firm: bool
    yaml_rel: str
    branch: str = field(default="member", compare=False)


def project_relative_posix(root: Path, yaml: Path) -> str:
    resolved = yaml.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def name_slug(stem: str) -> str:
    """A file stem as a pipeline-name candidate: safe characters only, at most 56. May be empty."""
    slug = _DASH_RUNS.sub("-", _SLUG_BAD.sub("-", stem))
    slug = slug.lstrip("-._")[:_SLUG_MAX]
    return slug.rstrip("-.")


def _derived(root: Path, yaml_rel: str, stem: str) -> str:
    digest = hashlib.sha256(yaml_rel.encode()).hexdigest()[:6]
    slug = name_slug(stem)
    for base in (slug or "pipeline", "pipeline"):
        candidate = f"{base}-{digest}"
        if is_valid_name(candidate):
            return candidate
    return f"pipeline-{digest}"


def read_claim(out: Path, name: str) -> str | None:
    """The YAML path `out/<name>/PIPELINE` names, or None when there is no claim."""
    raw = read_small_bytes(out / name / layout_files("").claim) or b""
    # Only the writer's newline goes: spaces are valid at either end of a POSIX path.
    return raw.decode("utf-8", errors="replace").removesuffix("\n") or None


def _taken(root: Path, out: Path, name: str, yaml_rel: str) -> str | None:
    """The other YAML that holds `name`: by claim, or by a `pipelines/<name>/` folder."""
    claimed = read_claim(out, name)
    if claimed is not None and not same_member_claim(claimed, yaml_rel):
        return claimed
    member = held_member_path(root, name)
    if member is None:
        return None
    return member if member != yaml_rel else None


def name_pipeline(root: Path, out: Path, yaml: Path, declared: object) -> PipelineName:
    """The name a pipeline YAML runs under (plan 3.5), checking claims read-only.

    1. `<root>/pipelines/<dir>/pipeline.yaml` or `pipeline.decoy` is named `<dir>`; the folder must pass the engine's
       name rule and a differing `name:` is refused.
    2. Any other YAML with `name:` takes it; an invalid or already-held name is refused.
    3. Otherwise the file stem is slugged; a changed, empty, reserved or held slug gets
       `-<6 hex of sha256(root-relative path)>` and never refuses.

    Raises `LayoutError`.
    """
    yaml_rel = project_relative_posix(root, yaml)
    folder = member_path_name(root, yaml_rel)
    if folder is not None:
        if not is_valid_name(folder):
            raise PIPELINE_NAME_INVALID.error(name=folder)
        ensure_unambiguous(root, folder)
        if declared is not None and declared != folder:
            raise PIPELINE_NAME_MISMATCH.error(
                path=RawPath(yaml_rel), declared=declared, folder=folder
            )
        return PipelineName(folder, True, yaml_rel, "member")
    if declared is not None:
        if not is_valid_name(declared):
            raise PIPELINE_NAME_INVALID.error(name=declared)
        assert isinstance(declared, str)
        other = _taken(root, out, declared, yaml_rel)
        if other is not None:
            raise PIPELINE_NAME_COLLISION.error(
                name=declared, other=RawPath(other), claim=claim_file(declared)
            )
        return PipelineName(declared, True, yaml_rel, "declared")
    stem = yaml.name.rsplit(".", 1)[0] if "." in yaml.name else yaml.name
    slug = name_slug(stem)
    if slug == stem and is_valid_name(slug) and _taken(root, out, slug, yaml_rel) is None:
        return PipelineName(slug, False, yaml_rel, "stem")
    return PipelineName(_derived(root, yaml_rel, stem), False, yaml_rel, "hash")


__all__ = [
    "PIPELINES_DIR",
    "PIPELINE_FILES",
    "MemberKind",
    "PipelineName",
    "check_member_output",
    "ensure_unambiguous",
    "held_member_path",
    "is_valid_name",
    "member_destination",
    "member_file",
    "member_has_link",
    "member_path_name",
    "name_pipeline",
    "name_slug",
    "other_member_file",
    "present_files",
    "project_relative_posix",
    "read_claim",
    "same_member_claim",
]
