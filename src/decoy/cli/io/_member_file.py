"""The file names of a project member: `pipelines/<name>/pipeline.yaml` or `pipeline.decoy`.

This leaf owns the member folder, both file names and the rules that go with them: a link is not a
member, and a folder that holds both files is ambiguous (`layout.pipeline_file_ambiguous`) rather
than quietly running one of them. Every module that names a member file goes through here, so a
new file kind is one edit (`tests/sentry/io_policy/project_layout/test_member_file_names.py`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from decoy.cli.io._layout_errors import PIPELINE_FILE_AMBIGUOUS

PIPELINES_DIR = "pipelines"
PIPELINE_FILES: tuple[str, str] = ("pipeline.yaml", "pipeline.decoy")
MemberKind = Literal["yaml", "decoy"]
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


__all__ = [
    "PIPELINES_DIR",
    "PIPELINE_FILES",
    "MemberKind",
    "check_member_output",
    "ensure_unambiguous",
    "held_member_path",
    "member_destination",
    "member_file",
    "member_has_link",
    "member_path_name",
    "other_member_file",
    "present_files",
    "same_member_claim",
]
