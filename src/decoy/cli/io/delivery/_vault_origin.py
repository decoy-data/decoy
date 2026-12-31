"""Whether a vault, a masked file and a pipeline file are those of one run.

A vault does not record which run wrote a file. The publication record of a run folder
(`_decoy_publication.json`) does: it holds the digest of each delivered file, of the vault and
of the pipeline file. `PROVEN` needs all four of: the bytes of the masked file, the bytes of the
vault, the bytes of the pipeline file, and the file at the target path of the chosen table in
that record. Anything that cannot be checked is `UNPROVEN`. A record that names another vault,
or a file that is another table's target, is a contradiction that no statement of the user lifts.
The record is not signed: it catches a mistake, not a person who edits the run folder.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from decoy.cli.io._layout import RunFolder, placed_path
from decoy.cli.io._placement import claimed_run
from decoy.cli.io._small_file import UnsafeFileError, read_small_file

if TYPE_CHECKING:
    from decoy_engine.publication import Descriptor

_CHUNK = 1 << 20


class VaultOrigin(Enum):
    PROVEN = "proven"
    UNPROVEN = "unproven"
    OTHER_VAULT = "other_vault"
    OTHER_TABLE = "other_table"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(_CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _record(folder: Path) -> Descriptor | None:
    """The decoded publication record of a run folder, or None when there is no usable one."""
    from decoy_engine.publication import DESCRIPTOR_NAME, MAX_DESCRIPTOR_BYTES, decode_descriptor

    try:
        found = read_small_file(folder / DESCRIPTOR_NAME, MAX_DESCRIPTOR_BYTES + 1)
        return None if found is None else decode_descriptor(found.data)
    except (UnsafeFileError, ValueError):
        return None


def _target_of(targets: object, run: RunFolder, table: str) -> Path | None:
    """Where `table`'s declared file target lands inside `run`, or None when it does not."""
    entry = targets.get(table) if isinstance(targets, Mapping) else None
    raw = entry.get("path") if isinstance(entry, Mapping) else None
    return placed_path(run, raw) if isinstance(raw, str) else None


def vault_origin(
    *,
    masked: Path,
    vault: Path,
    pipeline_sha256: str,
    targets: object,
    table: str,
    pipeline: tuple[Path, str] | None,
) -> VaultOrigin:
    """Judge `vault` for `masked`, the file of `table`, against the record of its run folder.

    `pipeline` is `(project root, pipeline name)`, and `pipeline_sha256` hashes the bytes the
    config was parsed from. An `OSError` from reading `masked` or `vault` passes through.
    """
    if pipeline is None:
        return VaultOrigin.UNPROVEN
    run = claimed_run(*pipeline, masked)
    record = None if run is None else _record(run.path)
    if run is None or record is None:
        return VaultOrigin.UNPROVEN
    file = masked.resolve()
    listed = file.relative_to(run.path.resolve()).as_posix()
    artifact = next((a for a in record.artifacts if a.path == listed and a.role == "table"), None)
    if artifact is None:
        return VaultOrigin.UNPROVEN
    if record.vault is None or record.vault.sha256 != _sha256(vault):
        return VaultOrigin.OTHER_VAULT
    if _target_of(targets, run, table) != file:
        others = targets if isinstance(targets, Mapping) else {}
        elsewhere = any(_target_of(targets, run, name) == file for name in others)
        return VaultOrigin.OTHER_TABLE if elsewhere else VaultOrigin.UNPROVEN
    same = artifact.sha256 == _sha256(file) and record.pipeline_sha256 == pipeline_sha256
    return VaultOrigin.PROVEN if same else VaultOrigin.UNPROVEN
