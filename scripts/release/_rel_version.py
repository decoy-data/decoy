"""The documents a dispatched release run signs (build host only): publish, re-sign and rollback.

Each mode takes the authenticated live document and the target's sealed `version.json`, and
refuses before any key is loaded. The serial, dates, yanks and message come from
`release_expectations.document_policy`, so the next serial is the larger of the live serial plus
one and the current second.

`sign-doc-inputs` hands the offline signer one folder (`decoy-release-doc-inputs/v1`):
`doc-inputs.json` (mode, target version and the fingerprint of the key the target was signed
with), the sealed `version.json`, `inventory.json` and the `prior/` folder of the live document.
The inventory is loaded by the digest the signer is given, the prior is authenticated again and
the target key must still be the committed main key. This module opens no connection.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging.version import Version
from packaging_tools import (
    candidate,
    channel_document,
    release_evidence,
    release_inventory,
    sign_release,
)
from packaging_tools.release_expectations import PriorChannel, document_policy
from packaging_tools.verified_install import StepFailed

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import signing
from decoy.distribution import version_document as vd

PUBLISH, RESIGN, ROLLBACK = "publish", "resign", "rollback"
MODES = (PUBLISH, RESIGN, ROLLBACK)
SCHEMA = "decoy-release-doc-inputs/v1"
# A live document with this long left, or longer, is not renewed.
RESIGN_WINDOW = dt.timedelta(days=17)
_HEAD = "doc-inputs.json"
_SEALED = candidate.VERSION_DOCUMENT
_INVENTORY = "inventory.json"
_FIELDS = {"schema", "mode", "version", "signer"}
_SIG, _SSHSIG, _SHA256 = candidate.SIDECARS


@dataclass(frozen=True)
class DocInputs:
    """What the offline signer works from. ``live`` is None only for the first release."""

    mode: str
    version: str
    signer: str
    live: channel_document.Live | None
    sealed: bytes
    inventory: release_inventory.Inventory


def current_signer() -> str:
    """The fingerprint of the committed main key."""
    return signing.fingerprint(candidate.committed_pins().main_pem)


def require_signer(fingerprint: str) -> None:
    """A target is published, renewed or rolled back to only when the committed main key is the
    one that signed it."""
    if fingerprint != current_signer():
        raise StepFailed("rollback_key_rotated")


def _payload(live: channel_document.Live) -> dict[str, Any]:
    return vd.parse_document(live.document)


def _require_live(live: channel_document.Live | None) -> channel_document.Live:
    if live is None:
        channel_document.refuse_unreadable()
    return live


def _build(
    release: dict[str, Any],
    live: channel_document.Live | None,
    now: dt.datetime | None,
    *,
    also_yanked: tuple[str, ...] = (),
) -> bytes:
    """The next document: the release fields of ``release`` and the policy of the live one."""
    prior = live.prior if live else PriorChannel.first_release()
    policy = document_policy(now or dt.datetime.now(tz=dt.timezone.utc), prior)
    return vd.canonical_document_bytes(
        vd.build_document(
            latest=release["latest"],
            min_supported=release["min_supported"],
            artifacts=release["artifacts"],
            serial=policy.serial,
            yanked=sorted({*policy.yanked, *also_yanked}),
            message=policy.message,
            generated=policy.generated,
        )
    )


def publish_document(
    live: channel_document.Live | None, sealed: bytes, *, now: dt.datetime | None = None
) -> bytes:
    """The sealed release over the live yanks and message. A pre-release, a version that is not
    newer than the live one and a yanked version are refused."""
    target = vd.parse_document(sealed)
    latest = target["latest"]
    if Version(latest).is_prerelease:
        raise StepFailed("publish_prerelease_refused")
    if live is not None and (
        vd.compare_versions(latest, _payload(live)["latest"]) <= 0 or latest in live.prior.yanked
    ):
        raise StepFailed("publish_version_refused")
    return _build(target, live, now)


def resign_document(live: channel_document.Live, *, now: dt.datetime | None = None) -> bytes:
    """The live release again with a new serial and new dates. `next_document` first compares it
    with the target's sealed document."""
    return _build(_payload(live), live, now)


def rollback_document(
    live: channel_document.Live, sealed: bytes, *, now: dt.datetime | None = None
) -> bytes:
    """The older sealed release, with the version being left added to the yanks. A target that is
    yanked, below the live floor, a pre-release or not older than the live release is refused."""
    target, served = vd.parse_document(sealed), _payload(live)
    version = target["latest"]
    if (
        Version(version).is_prerelease
        or version in live.prior.yanked
        or vd.below_floor(version, served)
        or vd.compare_versions(version, served["latest"]) >= 0
    ):
        raise StepFailed("rollback_refused")
    return _build(target, live, now, also_yanked=(served["latest"],))


def next_document(
    mode: str,
    *,
    live: channel_document.Live | None,
    sealed: bytes,
    now: dt.datetime | None = None,
) -> bytes:
    """The bytes to sign for ``mode``, or its refusal. No key is involved."""
    if mode == PUBLISH:
        return publish_document(live, sealed, now=now)
    live = _require_live(live)
    if mode == RESIGN:
        if not channel_document.same_release(_payload(live), vd.parse_document(sealed)):
            channel_document.refuse_mismatch()
        return resign_document(live, now=now)
    return rollback_document(live, sealed, now=now)


def resign_due(live: channel_document.Live, *, now: dt.datetime | None = None) -> bool:
    """True when the live document has less than `RESIGN_WINDOW` left."""
    expires = dt.datetime.strptime(_payload(live)["expires"], vd.TIME_FORMAT)
    now = now or dt.datetime.now(tz=dt.timezone.utc)
    return expires.replace(tzinfo=dt.timezone.utc) - now < RESIGN_WINDOW


def write_signed(data: bytes, out: Path, key: Ed25519PrivateKey) -> None:
    """`version.json` and its three sidecars into the existing folder ``out``."""
    path = out / _SEALED
    sign_release.write_atomic(path, data)
    sign_release.sign_file(path, key)
    sign_release.sshsig_file(path, out / (_SEALED + _SSHSIG), key)
    digest = hashlib.sha256(data).hexdigest()
    sign_release.write_atomic(
        out / (_SEALED + _SHA256), manifest_mod.checksum_line(digest, _SEALED)
    )


def _check(inputs: DocInputs) -> None:
    """The rules both the writer and the loader apply."""
    if inputs.mode not in MODES:
        raise release_evidence.refused()
    require_signer(inputs.signer)
    release_inventory.check_sealed(inputs.inventory, inputs.version, inputs.sealed)
    if vd.parse_document(inputs.sealed)["latest"] != inputs.version:
        raise release_inventory.mismatch()
    if inputs.live is None and not (
        inputs.mode == PUBLISH and channel_document.is_first_release(inputs.version)
    ):
        channel_document.refuse_unreadable()


def write_doc_inputs(out: Path, inputs: DocInputs) -> str:
    """Write the folder ``out``, which must not exist, and return the inventory digest. Inputs the
    signer would refuse are refused here, before anyone is asked to approve."""
    _check(inputs)
    next_document(inputs.mode, live=inputs.live, sealed=inputs.sealed)
    head = {
        "schema": SCHEMA,
        "mode": inputs.mode,
        "version": inputs.version,
        "signer": inputs.signer,
    }
    files = release_evidence.prior_files(inputs.live)
    files[_HEAD] = signing.canonical_bytes(head)
    files[_SEALED] = inputs.sealed
    files[_INVENTORY] = inputs.inventory.to_bytes()
    release_evidence.write_tree(out, files)
    return hashlib.sha256(files[_INVENTORY]).hexdigest()


def load_doc_inputs(directory: Path, *, inventory_sha256: str) -> DocInputs:
    """The folder `write_doc_inputs` wrote, with exactly those files. ``inventory_sha256`` comes
    from the job that made the folder, not from the folder."""
    files = release_evidence.read_tree(directory)
    head = None
    try:
        head = candidate.strict_json(files[_HEAD])
    except (KeyError, ValueError, RecursionError):
        pass  # refused below
    if (
        not isinstance(head, dict)
        or set(head) != _FIELDS
        or head["schema"] != SCHEMA
        or not all(isinstance(value, str) for value in head.values())
        or not candidate.is_release_version(head["version"])
    ):
        raise release_evidence.refused()
    live = release_evidence.prior_from_files(files)
    wanted = {_HEAD, _SEALED, _INVENTORY, *release_evidence.prior_files(live)}
    if set(files) != wanted:
        raise release_evidence.refused()
    inventory = release_inventory.load_inventory(
        Path(directory) / _INVENTORY, sha256=inventory_sha256
    )
    inputs = DocInputs(
        head["mode"], head["version"], head["signer"], live, files[_SEALED], inventory
    )
    _check(inputs)
    return inputs


def sign_channel(data: bytes, sealed: bytes, out: Path, key: Ed25519PrivateKey) -> None:
    """Sign ``data`` and put the four files in ``out`` only when they pass the served-file check
    against ``sealed``. The files are the checked bytes."""
    with tempfile.TemporaryDirectory(prefix="decoy-channel-") as tmp:
        write_signed(data, Path(tmp), key)
        checked = channel_document.check_channel_files(Path(tmp), sealed=sealed)
    release_evidence.write_tree(out, checked.files)
