"""The update channel as the release tools read it: the live document, the prior rule and the
four served files.

Every signature is checked with the committed main pin (`candidate.committed_pins`). `read_live`
takes the network reader as an argument, so this module opens no connection. A refusal is
``ValueError("<code>")``, raised after its ``except`` block closes so no cause is carried.
Nothing here turns a failure into "there is no prior document": `read_live` returns None only for
a 404 on the document, and `is_first_release` says whether a caller may accept that.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Protocol
from urllib.parse import urlsplit

from packaging.version import Version

from decoy.distribution import key_rotation, signing
from decoy.distribution import manifest as manifest_mod
from decoy.distribution import version_document as vd
from packaging_tools import candidate, sign_release
from packaging_tools.release_expectations import PriorChannel, prior_from_document

RELEASE_INPUTS = Path(__file__).resolve().parent / "release_inputs.toml"
_NAME = candidate.VERSION_DOCUMENT
_SIG, _SSHSIG, _SHA256 = candidate.SIDECARS
_HOSTS = frozenset({urlsplit(vd.DEFAULT_URL).hostname or ""})
_SIGNATURE_LIMIT = 1024


class Getter(Protocol):
    def __call__(self, url: str, *, hosts: frozenset[str], limit: int) -> bytes | None: ...


@dataclass(frozen=True)
class Live:
    """An authenticated channel document. ``signer_pem`` is the old release key when that key,
    and not the committed one, verified it."""

    document: bytes
    signature: bytes
    signer_pem: str | None
    prior: PriorChannel


@dataclass(frozen=True)
class ChannelFiles:
    """`version.json` and its three sidecars by name, as the bytes that were checked."""

    files: Mapping[str, bytes]


def refuse_unreadable() -> NoReturn:
    """The one place ``channel_unreadable`` is raised. Call it outside an ``except`` block."""
    raise ValueError("channel_unreadable")


def refuse_mismatch() -> NoReturn:
    """The one place ``channel_document_mismatch`` is raised. Call it outside an ``except`` block."""
    raise ValueError("channel_document_mismatch")


def same_release(served: Mapping[str, object], approved: Mapping[str, object]) -> bool:
    """True when two parsed documents name the same release: ``latest``, ``min_supported`` and
    ``artifacts``. The dates, serial, yanks and message differ between renewals."""
    return all(served[k] == approved[k] for k in ("latest", "min_supported", "artifacts"))


def is_first_release(version: str) -> bool:
    """True when the release part of ``version`` is `first_release` of the release inputs: the
    only versions that may be released over a channel with no document yet."""
    if not candidate.is_release_version(version):
        return False
    first = tomllib.loads(RELEASE_INPUTS.read_text(encoding="utf-8"))["first_release"]
    return Version(version).release == Version(first).release


def _is_rotation_prior(document: bytes) -> bool:
    """True when ``document`` is the one the rotation ceremony pinned in the release inputs."""
    pinned = tomllib.loads(RELEASE_INPUTS.read_text(encoding="utf-8")).get("rotation_prior_sha256")
    return pinned == hashlib.sha256(document).hexdigest()


def _prior_under(document: bytes, signature: bytes, public_pem: str) -> PriorChannel | None:
    try:
        return prior_from_document(document, signature.decode("ascii").strip(), public_pem)
    except (ValueError, RecursionError):
        return None


def revoked_by_statement(public_pem: str, backup_pem: str) -> bool:
    """True when a rotation statement is committed and it revokes the key ``public_pem``, which
    must be exactly that key's canonical PEM: a loader skips text around the block, and the PEM
    is copied into a release artifact."""
    try:
        signing.require_canonical_pem(public_pem)
    except ValueError:
        return False
    previous = key_rotation.committed_previous(backup_pem)
    return previous is not None and signing.fingerprint_or_none(public_pem) in previous.revokes


def authenticate_prior(
    data: bytes, signature: bytes, *, previous_pem: str | None = None
) -> PriorChannel:
    """The one prior rule. ``data`` verifies under the committed main pin, or it is the document
    of a key rotation: a statement is committed and revokes ``previous_pem``, the digest of
    ``data`` is `rotation_prior_sha256`, and the signature verifies under ``previous_pem``.
    Anything else is ``channel_unreadable``."""
    pins = candidate.committed_pins()
    prior = _prior_under(data, signature, pins.main_pem)
    if (
        prior is None
        and previous_pem is not None
        and _is_rotation_prior(data)
        and revoked_by_statement(previous_pem, pins.backup_pem)
    ):
        prior = _prior_under(data, signature, previous_pem)
    if prior is None:
        refuse_unreadable()
    return prior


def _fetch(get: Getter, url: str, limit: int) -> bytes | None:
    try:
        return get(url, hosts=_HOSTS, limit=limit)
    except Exception:
        pass  # any reader failure is the one refusal below, with nothing of it kept
    refuse_unreadable()


def _previous_pem(
    document: bytes, signature: bytes, previous_pin: Callable[[str], str] | None
) -> str | None:
    """The pin of the release the live document names, asked for only when the committed key does
    not verify the document and its digest is the pinned one."""
    if previous_pin is None or not _is_rotation_prior(document):
        return None
    if _prior_under(document, signature, candidate.committed_pins().main_pem) is not None:
        return None
    try:
        latest = json.loads(document)["latest"]
        if candidate.is_release_version(latest):
            return previous_pin(latest)
    except Exception:
        pass  # refused below
    refuse_unreadable()


def read_live(get: Getter, *, previous_pin: Callable[[str], str] | None = None) -> Live | None:
    """The live document from the site, authenticated, or None when the site answers 404 for it.
    ``get`` is the network reader. ``previous_pin`` maps the live ``latest`` to the release key
    committed at that tag, for the first publish after a key rotation."""
    document = _fetch(get, vd.DEFAULT_URL, key_rotation.PRE_VERIFY_LIMIT)
    if document is None:
        return None
    signature = _fetch(get, vd.DEFAULT_URL + _SIG, _SIGNATURE_LIMIT)
    if signature is None:
        refuse_unreadable()
    previous_pem = _previous_pem(document, signature, previous_pin)
    prior = authenticate_prior(document, signature, previous_pem=previous_pem)
    return Live(document, signature, previous_pem, prior)


def check_live_sshsig(get: Getter, live: Live) -> None:
    """The site also serves the SSHSIG of the live document. `install.sh` uses it on a host
    without OpenSSL 3, so a watch that skips it can be green while those installs fail."""
    sshsig = _fetch(get, vd.DEFAULT_URL + _SSHSIG, _SIGNATURE_LIMIT)
    public_pem = live.signer_pem or candidate.committed_pins().main_pem
    if sshsig is None or not signed_by(live.document, live.signature, sshsig, public_pem):
        refuse_unreadable()


def _read_channel(directory: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for name in (_NAME, *(_NAME + suffix for suffix in candidate.SIDECARS)):
        path = Path(directory) / name
        if path.is_symlink() or not path.is_file():
            raise OSError("not a regular file")
        files[name] = path.read_bytes()
    return files


def signed_by(data: bytes, signature: bytes, sshsig: bytes, public_pem: str) -> bool:
    """True when both signature files hold over ``data`` under ``public_pem``: the detached
    ``.sig`` and the SSHSIG ``.sshsig``."""
    text = signature.decode("ascii").strip()
    if not signing.verify_detached(data, text, expected_public_pem=public_pem):
        return False
    with tempfile.TemporaryDirectory(prefix="decoy-signed-") as tmp:
        signed, proof = Path(tmp) / "signed", Path(tmp) / "signed.sshsig"
        signed.write_bytes(data)
        proof.write_bytes(sshsig)
        return sign_release.sshsig_verify(signed, proof, public_pem)


def _served_matches(files: Mapping[str, bytes], sealed: bytes, public_pem: str) -> bool:
    data = files[_NAME]
    if files[_NAME + _SHA256] != manifest_mod.checksum_line(
        hashlib.sha256(data).hexdigest(), _NAME
    ) or not signed_by(data, files[_NAME + _SIG], files[_NAME + _SSHSIG], public_pem):
        return False
    served, approved = vd.parse_document(data), vd.parse_document(sealed)
    vd.check_fresh(served)
    yanked = served["yanked"]
    return (
        same_release(served, approved)
        and (data == sealed or served["serial"] > approved["serial"])
        and isinstance(yanked, list)
        and served["latest"] not in yanked
    )


def check_channel_files(directory: Path, *, sealed: bytes) -> ChannelFiles:
    """Read `version.json` and its sidecars once and check them as one set against ``sealed``, the
    document of the verified release set: both signatures, the digest line, freshness, the same
    ``latest``, ``min_supported`` and ``artifacts``, the same bytes or a higher serial, and a
    ``latest`` that is not yanked. Callers serve or stage the returned bytes, not the files."""
    public_pem = candidate.committed_pins().main_pem
    try:
        files = _read_channel(directory)
        ok = _served_matches(files, sealed, public_pem)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        ok = False
    if not ok:
        refuse_mismatch()
    return ChannelFiles(files)
