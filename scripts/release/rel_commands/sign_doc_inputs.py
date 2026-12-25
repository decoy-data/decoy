"""`sign-doc-inputs`: every network read of a dispatched run, and no key.

`publish` takes the sealed document, the inventory and the signer fingerprint of `check-run`.
`resign` (the live release) and `rollback` (`--version`) read their target from the public
release: `from_release` rebuilds the inventory from the signed candidate, so this works after the
run's artifacts expire. A rollback also reads the sealed document of the live release. It writes
the folder `sign-doc` reads and prints as job outputs `changed=`, `version=` (the target, which a
re-sign has no input for), `inventory_sha256=` and `inputs_sha256=` (the whole folder).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import _rel_chain
import _rel_inputs
import _rel_version
from packaging_tools import (
    candidate,
    channel_document,
    release_evidence,
    release_inventory,
    release_net,
)
from packaging_tools.verified_install import StepFailed

from decoy.distribution import key_rotation
from decoy.distribution import version_document as vd

_FILE_LIMIT = key_rotation.PRE_VERIFY_LIMIT
_PUBLISH_ONLY = ("inventory", "inventory_sha256", "sealed", "signer")
_SIG, _SSHSIG, _ = candidate.SIDECARS
_EXPIRED_NOTICE = "release_pipeline: notice: the live channel document has expired\n"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", required=True, choices=_rel_version.MODES)
    parser.add_argument("--version")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--inventory-sha256")
    parser.add_argument("--sealed", type=Path)
    parser.add_argument("--signer")


def _check_options(args: argparse.Namespace) -> None:
    """`publish` needs the version and the four `check-run` values, `rollback` the version only
    and `resign` neither."""
    publish = args.mode == _rel_version.PUBLISH
    given = [getattr(args, name) is not None for name in _PUBLISH_ONLY]
    wants_version = args.mode != _rel_version.RESIGN
    if given != [publish] * len(given) or (args.version is not None) is not wants_version:
        raise release_evidence.refused()


def _public_files(version: str) -> dict[str, bytes]:
    """The signed listing files and the sealed document of the public release. A missing file is
    left out, and the inventory check refuses the set."""
    files: dict[str, bytes] = {}
    for name in (*release_inventory.UNLISTED, candidate.VERSION_DOCUMENT):
        data = release_net.public_asset(version, name, limit=_FILE_LIMIT)
        if data is not None:
            files[name] = data
    return files


def _refuse_revoked_target(
    listing: dict[str, bytes], version: str, previous_pin: Callable[[str], str]
) -> None:
    """Name the refusal for a target that a revoked key signed. ``previous_pin`` gives the release
    key committed at the target's tag. Any other set the committed key did not sign is left to
    `from_release`."""
    record = candidate.CANDIDATE_NAME
    names = (record, record + _SIG, record + _SSHSIG)
    if not all(name in listing for name in names):
        return
    data, signature, sshsig = (listing[name] for name in names)
    pins = candidate.committed_pins()
    try:
        if channel_document.signed_by(data, signature, sshsig, pins.main_pem):
            return
        if key_rotation.committed_previous(pins.backup_pem) is None:
            return  # no key was ever revoked
        old = previous_pin(version)
        revoked = channel_document.revoked_by_statement(old, pins.backup_pem)
        revoked = revoked and channel_document.signed_by(data, signature, sshsig, old)
    except (ValueError, StepFailed):  # a tag without a readable key file names no revoked key
        return
    if revoked:
        raise StepFailed("rollback_key_rotated")


def _public_target(
    version: str, previous_pin: Callable[[str], str] | None
) -> tuple[bytes, release_inventory.Inventory]:
    _rel_chain.version_from_tag(f"v{version}")  # the grammar, before the name reaches a URL
    files = _public_files(version)
    sealed = files.pop(candidate.VERSION_DOCUMENT, None)
    if previous_pin is not None:
        _refuse_revoked_target(files, version, previous_pin)
    inventory = release_inventory.from_release(files)
    if sealed is None:
        raise release_inventory.mismatch()
    return sealed, inventory


def _sealed_file(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        pass  # refused below
    raise release_inventory.mismatch()


def run(
    args: argparse.Namespace, previous_pin: Callable[[str], str] | None = _rel_inputs.tag_pin
) -> int:
    """``previous_pin`` maps a version to the release key committed at its tag. It is used only
    after a key rotation; without it that case is refused."""
    _check_options(args)
    live = channel_document.read_live(release_net.get, previous_pin=previous_pin)
    version = args.version
    if args.mode == _rel_version.RESIGN:
        if live is None:
            channel_document.refuse_unreadable()
        version = vd.parse_document(live.document)["latest"]
        if _rel_version.expired(live):  # renewing it is what this mode is for
            sys.stderr.write(_EXPIRED_NOTICE)
    current = None
    if args.mode == _rel_version.PUBLISH:
        inventory = release_inventory.load_inventory(args.inventory, sha256=args.inventory_sha256)
        sealed, signer = _sealed_file(args.sealed), args.signer
    else:
        sealed, inventory = _public_target(version, previous_pin)
        signer = _rel_version.current_signer()  # `from_release` checked both signatures with it
    if args.mode == _rel_version.ROLLBACK:
        if live is None:
            channel_document.refuse_unreadable()
        latest = vd.parse_document(live.document)["latest"]
        current, listed = _public_target(latest, previous_pin)
        release_inventory.check_sealed(listed, latest, current)
    inventory_digest, inputs_digest = _rel_version.write_doc_inputs(
        args.out,
        _rel_version.DocInputs(args.mode, version, signer, live, sealed, inventory, current),
    )
    changed = args.mode != _rel_version.RESIGN or live is None or _rel_version.resign_due(live)
    print(f"changed={'true' if changed else 'false'}")
    print(f"version={version}")
    print(f"inventory_sha256={inventory_digest}")
    print(f"inputs_sha256={inputs_digest}")
    return 0
