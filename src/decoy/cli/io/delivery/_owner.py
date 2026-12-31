"""Who owns a file in a project's `out/` folder: the project, the member and the run.

Read-only, and by the rules publication writes with: the pipeline folder is found by directory
identity (`out` may be a link inside the project), the claim names a member rather than a file
(`pipeline.yaml` converted to `pipeline.decoy` is the same member), and the pipeline the claim
names must still be the one `decoy run` would put there.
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
class RunOwner:
    root: Path  # the project
    name: str  # the pipeline's folder name under `out/`
    run: RunFolder


def _claim_holds(root: Path, name: str, claimed: str) -> bool:
    """True when the pipeline the claim names exists and still runs under `name`."""
    member = member_path_name(root, claimed)
    try:
        yaml = member_file(root, member) if member else contained_path(root, claimed)
        if yaml is None:
            return False
        declared = load_config_mapping(yaml).get("name")
        return pipeline_identity(yaml, declared, Project(root=root))[1].name == name
    except (ConfigFileError, OSError, LayoutError):
        return False


def run_owner(file: Path) -> RunOwner | None:
    """The owner of the run folder that holds `file`, when a claim vouches for it, else None.

    A look-alike `out/<name>/<run-id>/` has no claim and no owner.
    """
    for run in file.resolve().parents:
        folder = run.parent
        claimed = read_claim(folder.parent, folder.name) if is_run_id(run.name) else None
        if claimed is None:
            continue
        for root in folder.parents:
            if same_path(pipeline_folder(root, folder.name), folder) and _claim_holds(
                root, folder.name, claimed
            ):
                return RunOwner(root, folder.name, RunFolder(run, run.name))
    return None
