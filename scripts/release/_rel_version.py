"""The documents a dispatched release run signs (build host only): publish, re-sign and rollback.

Each mode takes the authenticated live document and the target's sealed `version.json`, and
refuses before any key is loaded. The serial, dates, yanks and message come from
`release_expectations.document_policy`, so the next serial is the larger of the live serial plus
one and the current second.

`sign-doc-inputs` hands the offline signer one folder (`decoy-release-doc-inputs/v1`):
`doc-inputs.json` (mode, target version and the fingerprint of the key the target was signed
with), the sealed `version.json`, `inventory.json`, the `prior/` folder of the live document and,
for a rollback, `current.json`, the sealed document of the live release. The signer is given the
digest of the whole folder and checks it before it reads any file as data: the live document
alone would pass as long as it is one the key once signed. The prior is then authenticated again
and the target key must still be the committed main key. This module opens no connection.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NoReturn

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

from decoy.distribution import signing
from decoy.distribution import version_document as vd

PUBLISH, RESIGN, ROLLBACK = "publish", "resign", "rollback"
MODES = (PUBLISH, RESIGN, ROLLBACK)
SCHEMA = "decoy-release-doc-inputs/v1"
# A live document with this long left, or longer, is not renewed.
RESIGN_WINDOW = dt.timedelta(days=17)
# GitHub keeps the files of a tag run for 90 days. A publish that starts by this age leaves 30 of
# them for a second attempt, which downloads the same files.
PUBLISH_WINDOW = dt.timedelta(days=60)
_HEAD = "doc-inputs.json"
_SEALED = candidate.VERSION_DOCUMENT
_INVENTORY = "inventory.json"
_CURRENT = "current.json"
_FIELDS = {"schema", "mode", "version", "signer"}


@dataclass(frozen=True)
class DocInputs:
    """What the offline signer works from. ``live`` is None only for the first release."""

    mode: str
    version: str
    signer: str
    live: channel_document.Live | None
    sealed: bytes
    inventory: release_inventory.Inventory
    # The sealed document of the live release, for a rollback only.
    current: bytes | None = None


def utc_now() -> dt.datetime:
    return dt.datetime.now(tz=dt.timezone.utc)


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
    floor: int = 0,
) -> bytes:
    """The next document: the release fields of ``release`` and the policy of the live one. The
    serial also passes ``floor``, the serial of the sealed document it is checked against."""
    prior = live.prior if live else PriorChannel.first_release()
    prior = replace(prior, serial=max(prior.serial, floor))
    policy = document_policy(now or utc_now(), prior)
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


def _refuse_version() -> NoReturn:
    raise StepFailed("publish_version_refused")


def require_unmoved(
    prepared: channel_document.Live | None, live: channel_document.Live | None
) -> None:
    """The live document is still the one the new document was built from. Another one means that
    a second update went live since, and the new serial can be too low or drop a yank."""
    if (prepared and prepared.document) != (live and live.document):
        _refuse_version()


def require_recent_run(sealed: bytes) -> None:
    """The tag run that signed ``sealed`` is young enough to publish. The document's `generated`
    is the creation time of that run, which `check-run` compared with the GitHub answer."""
    generated = dt.datetime.strptime(vd.parse_document(sealed)["generated"], vd.TIME_FORMAT)
    if utc_now() - generated.replace(tzinfo=dt.timezone.utc) > PUBLISH_WINDOW:
        raise StepFailed("publish_run_too_old")


def publish_document(
    live: channel_document.Live | None, sealed: bytes, *, now: dt.datetime | None = None
) -> bytes:
    """The sealed release over the live yanks and message. A pre-release, a version that is not
    newer than the live one and a yanked version are refused. So is a live document, or none, that
    lacks a yank the sealed one carries: the tag run saw it, so this read is out of date."""
    target = vd.parse_document(sealed)
    latest = target["latest"]
    if Version(latest).is_prerelease:
        raise StepFailed("publish_prerelease_refused")
    if live is not None and (
        vd.compare_versions(latest, _payload(live)["latest"]) <= 0 or latest in live.prior.yanked
    ):
        _refuse_version()
    if not set(target["yanked"]) <= set(live.prior.yanked if live else ()):
        channel_document.refuse_mismatch()
    return _build(target, live, now, floor=target["serial"])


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
    # `min_supported` is the target's sealed value, not the live one (settled in the release
    # plan), so it can come out lower than the live floor. A target below that floor is already
    # refused above.
    return _build(target, live, now, also_yanked=(served["latest"],), floor=target["serial"])


def _refuse_stale(live: channel_document.Live, current: bytes) -> None:
    """A published document has a higher serial than the sealed one of the release it names, so a
    lower one is a copy that is out of date, for example from a cache."""
    sealed = vd.parse_document(current)
    if sealed["latest"] != _payload(live)["latest"] or live.prior.serial < sealed["serial"]:
        channel_document.refuse_mismatch()


def next_document(
    mode: str,
    *,
    live: channel_document.Live | None,
    sealed: bytes,
    current: bytes | None = None,
    now: dt.datetime | None = None,
) -> bytes:
    """The bytes to sign for ``mode``, or its refusal. No key is involved. A rollback also needs
    ``current``, the sealed document of the live release."""
    if mode == PUBLISH:
        return publish_document(live, sealed, now=now)
    live = _require_live(live)
    if mode == RESIGN:
        if not channel_document.same_release(_payload(live), vd.parse_document(sealed)):
            channel_document.refuse_mismatch()
        _refuse_stale(live, sealed)
        return resign_document(live, now=now)
    if current is None:
        raise release_evidence.refused()
    _refuse_stale(live, current)
    return rollback_document(live, sealed, now=now)


def time_left(live: channel_document.Live, now: dt.datetime | None = None) -> dt.timedelta:
    """How long clients will still accept the live document."""
    expires = dt.datetime.strptime(_payload(live)["expires"], vd.TIME_FORMAT)
    return expires.replace(tzinfo=dt.timezone.utc) - (now or utc_now())


def resign_due(live: channel_document.Live, *, now: dt.datetime | None = None) -> bool:
    """True when the live document has less than `RESIGN_WINDOW` left."""
    return time_left(live, now) < RESIGN_WINDOW


def expired(live: channel_document.Live, *, now: dt.datetime | None = None) -> bool:
    """The clients' rule, `version_document.check_fresh`."""
    try:
        vd.check_fresh(_payload(live), now=now or utc_now())
    except ValueError:
        return True
    return False


def _write_signed(data: bytes, out: Path, key: Ed25519PrivateKey) -> None:
    """`version.json` and its three sidecars into the existing folder ``out``."""
    sign_release.write_atomic(out / _SEALED, data)
    sign_release.write_sidecars(out / _SEALED, key)


def _folder_digest(files: Mapping[str, bytes]) -> str:
    """SHA-256 of the canonical JSON that maps every file name to its SHA-256."""
    names = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    try:
        return hashlib.sha256(signing.canonical_bytes(names)).hexdigest()
    except UnicodeError:
        pass  # a file name that is not UTF-8, refused below
    raise release_evidence.refused()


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


def write_doc_inputs(out: Path, inputs: DocInputs) -> tuple[str, str]:
    """Write the folder ``out``, which must not exist, and return the inventory digest and the
    folder digest. Inputs the signer would refuse are refused here, before anyone is asked to
    approve."""
    _check(inputs)
    next_document(inputs.mode, live=inputs.live, sealed=inputs.sealed, current=inputs.current)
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
    if inputs.current is not None:
        files[_CURRENT] = inputs.current
    release_evidence.write_tree(out, files)
    return hashlib.sha256(files[_INVENTORY]).hexdigest(), _folder_digest(files)


def load_doc_inputs(directory: Path, *, inventory_sha256: str, inputs_sha256: str) -> DocInputs:
    """The folder `write_doc_inputs` wrote. Both digests come from the job that made it, not from
    the folder. The folder digest is checked before any file is read as data."""
    files = release_evidence.read_tree(directory)
    if _folder_digest(files) != inputs_sha256:
        raise release_evidence.refused()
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
    if head["mode"] == ROLLBACK:
        wanted.add(_CURRENT)
    if set(files) != wanted:
        raise release_evidence.refused()
    inventory = release_inventory.load_inventory(
        Path(directory) / _INVENTORY, sha256=inventory_sha256
    )
    inputs = DocInputs(
        head["mode"],
        head["version"],
        head["signer"],
        live,
        files[_SEALED],
        inventory,
        files.get(_CURRENT),
    )
    _check(inputs)
    return inputs


def sign_channel(data: bytes, sealed: bytes, out: Path, key: Ed25519PrivateKey) -> str:
    """Sign ``data`` and put the four files in ``out`` only when they pass the served-file check
    against ``sealed``. The files are the checked bytes. Returns their folder digest."""
    with tempfile.TemporaryDirectory(prefix="decoy-channel-") as tmp:
        _write_signed(data, Path(tmp), key)
        checked = channel_document.check_channel_files(Path(tmp), sealed=sealed)
    release_evidence.write_tree(out, checked.files)
    return _folder_digest(checked.files)


def add_signed_arguments(
    parser: argparse.ArgumentParser, *, instead_of_inputs: str | None = None
) -> None:
    """The options of `load_signed`: two folders, and the digests their jobs gave out.
    ``instead_of_inputs`` names an option a caller takes in place of the two folders."""
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--inputs", type=Path)
    if instead_of_inputs is not None:
        source.add_argument(instead_of_inputs, type=Path)
    parser.add_argument("--channel", type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    for name in ("--inputs-sha256", "--channel-sha256"):
        parser.add_argument(name)


def load_signed(args: argparse.Namespace) -> tuple[DocInputs, channel_document.ChannelFiles]:
    """What `sign-doc-inputs` prepared and what `sign-doc` signed from it, each only with the
    digest of the job that made it. The three commands of the publish job start here, so no
    upload, seal or website credential comes before a check of everything the job needs. Another
    genuine document of the same release would pass the signature checks alone."""
    if args.channel is None:
        raise release_evidence.refused()
    inputs = load_doc_inputs(
        args.inputs, inventory_sha256=args.inventory_sha256, inputs_sha256=args.inputs_sha256
    )
    channel = channel_document.check_channel_files(args.channel, sealed=inputs.sealed)
    if _folder_digest(channel.files) != args.channel_sha256:
        channel_document.refuse_mismatch()
    return inputs, channel
