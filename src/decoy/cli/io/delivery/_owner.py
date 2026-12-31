"""Who owns a file in a project's `out/` folder: the claim on its run, and the project.

Read-only, and by the rules publication writes with: a run folder sits under a pipeline folder
with a claim, the claim names a member rather than a file (`pipeline.yaml` converted to
`pipeline.decoy` is the same member), and the pipeline's name comes from the claimed pipeline.
`out/<name>` is matched to the folder by directory identity, so `out` or `out/<name>` may be a
link inside the project.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decoy._config_file import ConfigFileError, load_config_mapping
from decoy.cli.io._layout import (
    RunFolder,
    contained_path,
    pipeline_folder,
    pipeline_identity,
    same_path,
)
from decoy.cli.io._layout_errors import LayoutError
from decoy.cli.io._member_file import member_file, member_path_name, read_claim
from decoy.cli.io._project import Project
from decoy.cli.io._run_id import is_run_id


@dataclass(frozen=True)
class RunClaim:
    folder: Path  # the pipeline folder that holds the run, links resolved
    claimed: str  # the pipeline its claim names, as written
    run: RunFolder


@dataclass(frozen=True)
class RunOwner:
    root: Path  # the project
    claim: RunClaim


def run_claim(file: Path) -> RunClaim | None:
    """The claimed run folder that holds `file`, else None.

    A look-alike `out/<name>/<run-id>/` has no claim.
    """
    for run in file.resolve().parents:
        folder = run.parent
        claimed = read_claim(folder.parent, folder.name) if is_run_id(run.name) else None
        if claimed is not None:
            return RunClaim(folder, claimed, RunFolder(run, run.name))
    return None


def _claimed_name(root: Path, claimed: str) -> str | None:
    """The name the claimed pipeline of the project at `root` runs under, when it still does."""
    member = member_path_name(root, claimed)
    try:
        yaml = member_file(root, member) if member else contained_path(root, claimed)
        if yaml is None:
            return None
        declared = load_config_mapping(yaml).get("name")
        return pipeline_identity(yaml, declared, Project(root=root))[1].name
    except (ConfigFileError, OSError, LayoutError):
        return None


def run_owner(claim: RunClaim) -> RunOwner | None:
    """The project that holds the claimed pipeline and this run folder, else None."""
    for root in claim.folder.parents:
        name = _claimed_name(root, claim.claimed)
        if name is not None and same_path(pipeline_folder(root, name), claim.folder):
            return RunOwner(root, claim)
    return None
