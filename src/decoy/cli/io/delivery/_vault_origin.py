"""Whether a vault, a masked file and a pipeline file are those of one run.

A vault does not record which run wrote a file. The publication record beside the file
(`_decoy_publication.json`) does: it holds the digest of each delivered file, of the vault and
of the pipeline file. It names no table, so the table comes from the chosen config's targets.
`PROVEN` needs a run folder whose claim in the chosen project names the chosen pipeline's member
(`_owner`), the file named as it is and not by a link, and all four of: the bytes of the masked file, the bytes of the vault, the
bytes of the pipeline file, and the file at the target path of the chosen table. Anything that cannot be checked is
`UNPROVEN`. A claim that names another member, a record that names another vault, or a file that is
another table's target, is a contradiction that no statement of the user lifts.
The record is not signed: it catches a mistake, not a person who edits the run folder.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from decoy.cli.io._layout import contained_path, declared_file_path, same_path
from decoy.cli.io._member_file import same_member_claim
from decoy.cli.io._small_file import UnsafeFileError, read_small_file
from decoy.cli.io.delivery._owner import run_claim, run_owner
from decoy.distribution.manifest import sha256_file

if TYPE_CHECKING:
    from decoy_engine.publication import Descriptor


class VaultOrigin(Enum):
    PROVEN = "proven"
    UNPROVEN = "unproven"
    OTHER_PIPELINE = "other_pipeline"
    OTHER_VAULT = "other_vault"
    OTHER_TABLE = "other_table"


@dataclass(frozen=True)
class Pair:
    """A masked file and a vault, with the digests they had before being read.

    Links to folders (`current`) are resolved once. The masked file keeps the name it was given
    by, so a link there stays visible and its suffix still picks the reader.
    """

    masked: Path
    vault: Path
    masked_sha256: str
    vault_sha256: str

    @classmethod
    def of(cls, masked: Path, vault: Path) -> Pair:
        masked, vault = masked.parent.resolve() / masked.name, vault.resolve()
        return cls(masked, vault, sha256_file(masked), sha256_file(vault))

    def changed(self) -> bool:
        """True when either file no longer holds what was judged, or cannot be read."""
        try:
            return Pair.of(self.masked, self.vault) != self
        except OSError:
            return True


def _record_beside(file: Path) -> tuple[Path, Descriptor] | None:
    """The nearest folder above `file` that holds a publication record, and the record."""
    from decoy_engine.publication import DESCRIPTOR_NAME, MAX_DESCRIPTOR_BYTES, decode_descriptor

    folder = next((f for f in file.parents if os.path.lexists(f / DESCRIPTOR_NAME)), None)
    if folder is None:
        return None
    try:
        found = read_small_file(folder / DESCRIPTOR_NAME, MAX_DESCRIPTOR_BYTES + 1)
        return None if found is None else (folder, decode_descriptor(found.data))
    except (UnsafeFileError, ValueError):
        return None


def _declared(targets: object, table: str) -> str | None:
    return declared_file_path(targets.get(table)) if isinstance(targets, Mapping) else None


def _linked(folder: Path, raw: str | None) -> bool:
    """True when the table file `raw` of `folder` is reached through a link."""
    placed = None if raw is None else contained_path(folder, raw)
    return raw is not None and placed != Path(os.path.normpath(folder / raw))


def _is_target(folder: Path, targets: object, table: str, file: Path) -> bool:
    raw = _declared(targets, table)
    return raw is not None and contained_path(folder, raw) == file


def vault_origin(
    pair: Pair,
    *,
    pipeline_sha256: str,
    targets: object,
    table: str,
    pipeline: tuple[Path, str],
) -> VaultOrigin:
    """Judge `pair` for `table` against the record beside the masked file.

    `pipeline` is `(project root, path from the root)` of the chosen config, and `pipeline_sha256`
    hashes the bytes it was parsed from.
    """
    file = pair.masked.resolve()
    beside = _record_beside(file)
    if beside is None:
        return VaultOrigin.UNPROVEN
    folder, record = beside
    listed = file.relative_to(folder).as_posix()
    artifact = next((a for a in record.artifacts if a.path == listed and a.role == "table"), None)
    if artifact is None:
        return VaultOrigin.UNPROVEN
    root, member = pipeline
    claim = run_claim(file)
    owner = None if claim is None else run_owner(claim)
    elsewhere = owner is not None and not same_path(owner.root, root)
    if claim is not None and (elsewhere or not same_member_claim(claim.claimed, member)):
        return VaultOrigin.OTHER_PIPELINE
    if record.vault is None or record.vault.sha256 != pair.vault_sha256:
        return VaultOrigin.OTHER_VAULT
    others = (t for t in targets if t != table) if isinstance(targets, Mapping) else ()
    if any(
        _is_target(folder, targets, other, file) and not _linked(folder, _declared(targets, other))
        for other in others
    ):
        return VaultOrigin.OTHER_TABLE
    proven = (
        owner is not None
        and owner.claim.run.path == folder
        and not pair.masked.is_symlink()
        and _is_target(folder, targets, table, file)
        and artifact.sha256 == pair.masked_sha256
        and record.pipeline_sha256 == pipeline_sha256
    )
    return VaultOrigin.PROVEN if proven else VaultOrigin.UNPROVEN
