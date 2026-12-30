"""The files `library export --output` must never replace, beyond the library's own folders
(`_fs.write_export` holds those): the vaults, and the project's marker, pipelines, sources and
run pointers. The same identity check and code as the other commands' protected inputs."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from decoy._safe_messages import text_of
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import (
    OUTPUT_PATH_IS_SOURCE,
    InputPathRefusal,
    LayoutError,
    Phrase,
    find_project,
    list_pipelines,
    refuse_output_on_input,
)

if TYPE_CHECKING:
    from decoy.cli.library._cli import LibraryCommand
    from decoy.cli.library._paths import LibraryRoot

__all__ = ["refuse_protected_target"]

_SNIFF_BYTES = 64 * 1024  # the token vault names its table in the schema on the first pages


def refuse_protected_target(cmd: LibraryCommand, out: Path, root: LibraryRoot) -> LibraryRoot:
    """Refuse `layout.output_path_is_source` when `out` is a protected file, judged for the
    project of the current folder and for the one `out` sits in; an ordinary file passes. A
    project that cannot be read ends the command with its own layout code. Returns `root`."""
    failed: LayoutError | None = None
    try:
        _check(out, root.path)
    except LayoutError as exc:
        failed = exc
    if failed is not None:
        cmd.fail(text_of(failed), EXIT_INPUT, code=failed.code)
    return root


def _check(out: Path, library_root: Path) -> None:
    if _is_vault(out):
        raise InputPathRefusal(
            OUTPUT_PATH_IS_SOURCE.error(output=Phrase.OUTPUT, source=Phrase.VAULT_FILE)
        )
    held = [library_root / ".gitignore"]
    pipelines: list[Path] = []
    for root in _project_roots(out):
        project = find_project(root, None)
        if project.implicit:
            continue
        held.append(project.root / "decoy.yaml")
        held.extend(project.root.glob("out/*/LATEST"))
        pipelines.extend(entry.yaml for entry in list_pipelines(project))
    refuse_output_on_input(
        out, *((Phrase.PROJECT_FILE, path) for path in held), pipelines=tuple(pipelines)
    )


def _project_roots(out: Path) -> list[Path]:
    """The current folder and the nearest existing folder of `out`."""
    folder = out.absolute().parent
    while not folder.is_dir() and folder != folder.parent:
        folder = folder.parent
    return list(dict.fromkeys((Path.cwd().resolve(), folder.resolve())))


def _is_vault(path: Path) -> bool:
    """A vault by its content, wherever it is: the engine's header, or the token vault's table."""
    try:
        if not path.is_file():
            return False
        with path.open("rb") as handle:
            head = handle.read(_SNIFF_BYTES)
    except (OSError, ValueError):
        return False
    return head.startswith(b"DCYVAULT") or (
        head.startswith(b"SQLite format 3\x00") and b"token_map" in head
    )
