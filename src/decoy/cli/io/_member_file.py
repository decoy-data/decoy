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


def present_files(root: Path, name: str) -> list[Path]:
    """The member files of `name` that are regular files, in `PIPELINE_FILES` order."""
    folder = _folder(root, name)
    return [p for p in (folder / f for f in PIPELINE_FILES) if p.is_file()]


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
        found = present_files(root, name)
    except OSError:
        return None
    if len(found) > 1:
        raise PIPELINE_FILE_AMBIGUOUS.error(folder=_folder(root, name))
    return found[0] if found else None


def member_destination(root: Path, name: str, kind: MemberKind) -> Path:
    """Where a new member of `kind` goes. Raises `LayoutError` when the other kind already exists."""
    folder = _folder(root, name)
    mine, other = (
        folder / PIPELINE_FILES[_KINDS.index(kind)],
        folder / PIPELINE_FILES[1 - _KINDS.index(kind)],
    )
    if other.exists() or other.is_symlink():
        raise PIPELINE_FILE_AMBIGUOUS.error(folder=folder)
    return mine


def other_member_file(path: Path) -> Path | None:
    """The sibling member file of the other kind, when `path` is a member file and it exists."""
    if path.name not in PIPELINE_FILES:
        return None
    other = path.with_name(PIPELINE_FILES[1 - PIPELINE_FILES.index(path.name)])
    return other if other.is_file() else None


__all__ = [
    "PIPELINES_DIR",
    "PIPELINE_FILES",
    "MemberKind",
    "member_destination",
    "member_file",
    "member_has_link",
    "other_member_file",
    "present_files",
]
