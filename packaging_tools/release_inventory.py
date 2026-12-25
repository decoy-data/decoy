"""The inventory of a release set: all 36 names with their SHA-256 (`decoy-release-inventory/v1`).

`SHA256SUMS` lists neither itself nor `candidate.json` and its two signatures, so no other list
covers the whole set. A writer takes an `Inventory` from `load_inventory`, which gives one only
for the digest the caller already holds, and compares files with it; it never makes its own
expected values. A refusal is ``ValueError("release_inventory_mismatch")``.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import signing
from packaging_tools import candidate, channel_document, sign_release

SCHEMA = "decoy-release-inventory/v1"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SIG, _SSHSIG, _ = candidate.SIDECARS
_RECORD = candidate.CANDIDATE_NAME
# The files of a set that `SHA256SUMS` does not list.
UNLISTED = (candidate.SUMS_NAME, _RECORD, _RECORD + _SIG, _RECORD + _SSHSIG)


def mismatch() -> ValueError:
    """The one place ``release_inventory_mismatch`` is made."""
    return ValueError("release_inventory_mismatch")


@dataclass(frozen=True)
class Inventory:
    version: str
    files: Mapping[str, str]

    def to_bytes(self) -> bytes:
        """The canonical JSON form. Its SHA-256 is the digest that is passed between jobs."""
        return signing.canonical_bytes(
            {"schema": SCHEMA, "version": self.version, "files": dict(self.files)}
        )


def _inventory(version: object, files: object) -> Inventory:
    """The one constructor of a checked inventory: the names are exactly those of the set of
    ``version`` and every digest is 64 lower-case hex characters."""
    if (
        not isinstance(version, str)
        or not candidate.is_release_version(version)
        or not isinstance(files, dict)
        or set(files) != set(candidate.expected_release_set(version, candidate.release_targets()))
        or not all(isinstance(v, str) and _DIGEST.fullmatch(v) for v in files.values())
    ):
        raise mismatch()
    return Inventory(version, files)


def _digests(directory: Path) -> dict[str, str]:
    """The SHA-256 of every entry of ``directory``, each of which must be a regular file."""
    try:
        with os.scandir(directory) as entries:
            found = {e.name: e.is_file(follow_symlinks=False) for e in entries}
        if all(found.values()):
            return {name: manifest_mod.sha256_file(Path(directory) / name) for name in found}
    except OSError:
        pass  # refused below
    raise mismatch()


def write_inventory(dist: Path, out: Path) -> str:
    """Write the inventory of the set in ``dist`` and return the digest of the file written. The
    expected digests come from the signed record (`from_release`), and every file must match them,
    so bytes that changed after the caller's own check are refused."""
    found = _digests(dist)
    try:
        inventory = from_release({name: (Path(dist) / name).read_bytes() for name in UNLISTED})
    except OSError:
        inventory = None
    if inventory is None or found != dict(inventory.files):
        raise mismatch()
    data = inventory.to_bytes()
    try:
        sign_release.write_atomic(out, data)
        return hashlib.sha256(data).hexdigest()
    except OSError:
        pass  # refused below
    raise mismatch()


def load_inventory(path: Path, *, sha256: str) -> Inventory:
    """The inventory in ``path``, only when the file's digest is ``sha256``."""
    try:
        data = Path(path).read_bytes()
        if hashlib.sha256(data).hexdigest() == sha256:
            value = candidate.strict_json(data)
            if (
                set(value) == {"schema", "version", "files"}
                and value["schema"] == SCHEMA
                and signing.canonical_bytes(value) == data
            ):
                return _inventory(value["version"], value["files"])
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass  # refused below
    raise mismatch()


def from_release(files: Mapping[str, bytes]) -> Inventory:
    """The inventory of a published set, for when the run's artifacts have expired. ``files`` holds
    `SHA256SUMS`, `candidate.json` and its two signatures. Both signatures must hold under the
    committed main pin and `SHA256SUMS` must be the one the record names; its lines give the other
    32 digests."""
    public_pem = candidate.committed_pins().main_pem
    try:
        if set(files) == set(UNLISTED) and channel_document.signed_by(
            files[_RECORD], files[_RECORD + _SIG], files[_RECORD + _SSHSIG], public_pem
        ):
            record = candidate.check_candidate(candidate.strict_json(files[_RECORD]))
            sums = files[candidate.SUMS_NAME]
            listing = candidate.parse_sums(sums.decode("utf-8"))
            if hashlib.sha256(sums).hexdigest() == record["sha256sums_sha256"] and not set(
                listing
            ) & set(UNLISTED):
                own = {name: hashlib.sha256(files[name]).hexdigest() for name in UNLISTED}
                return _inventory(record["cli_version"], listing | own)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass  # refused below
    raise mismatch()


def check_files(directory: Path, inventory: Inventory) -> None:
    """Refuse ``directory`` unless it holds exactly the inventory's files with its bytes."""
    if _digests(directory) != dict(inventory.files):
        raise mismatch()


def check_sealed(inventory: Inventory, version: str, sealed: bytes) -> None:
    """Refuse unless ``inventory`` is of ``version`` and ``sealed`` is its `version.json`."""
    name = candidate.VERSION_DOCUMENT
    if inventory.version != version or inventory.files[name] != hashlib.sha256(sealed).hexdigest():
        raise mismatch()
