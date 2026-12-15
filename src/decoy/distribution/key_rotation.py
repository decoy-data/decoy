"""The key-rotation rules of the update channel: the one place that reads the rotation statement,
checks it and picks the key every update path verifies with.

The CLI pins a main release key and an offline backup key. A version document may carry one
extra top-level field, ``key_rotation``: standard base64 of a signed envelope (see
``signing.verify_envelope``) whose payload says "the main key is now K2; K1 is revoked". The
backup key signs it, so a leaked main key cannot vouch for its own successor. The base64 string
is opaque on purpose: ``install.sh`` finds document fields with ``grep`` over the canonical
bytes, and a nested payload carrying its own ``schema_version`` would be read first.

Payload (``cli-key-rotation/v1``)::

    {"schema_version": "cli-key-rotation/v1", "epoch": 2, "main_key": "<PEM>",
     "revokes": ["<sha256 hex of the raw key>", ...], "issued": "..."}

``epoch`` counts from 1 (the pinned key). ``revokes`` is cumulative, so a client that missed an
epoch still revokes every earlier key. There is no expiry: a client offline for a year must still
accept it. Pattern: the offline-root rotation of TUF
(https://theupdateframework.github.io/specification/latest/#update-root), cut to one backup key.

Every refusal is a ``TrustRefusal`` with one fixed code from ``errors.TrustCode`` and fixed text.
No document value, key text or exception text reaches a message, and each is raised after its
``except`` block closes, so ``__cause__`` and ``__context__`` stay empty. ``signing`` does all
the cryptography.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from decoy.distribution import release_key, signing, trust_state
from decoy.distribution.errors import InstallError, TrustCode, UnknownFormat

STATEMENT_SCHEMA = "cli-key-rotation/v1"
# The version-document schema tag lives here so the classification below needs no import of
# `version_document`, which imports this module.
DOCUMENT_SCHEMA_V1 = "cli-version-document/v1"
DOCUMENT_SCHEMA_PREFIX = DOCUMENT_SCHEMA_V1.removesuffix("v1")
# Largest document parsed before its signature is checked. Writers stay at half of it.
PRE_VERIFY_LIMIT = 64 * 1024

_STATEMENT_FILE = Path(__file__).resolve().parent / "key_rotation.json"


class TrustRefusal(InstallError):
    """A trust decision that refuses. ``code`` is the one fixed reason; the text carries nothing
    from the document, the keys or the state."""

    def __init__(self, code: TrustCode) -> None:
        super().__init__(f"refusing ({code.value})")
        self.code = code


@dataclass(frozen=True)
class TrustDecision:
    """What the resolver decided: the PEM of the main key to verify with, its epoch, the
    cumulative revoked fingerprints and the lowest serial a document of that epoch may carry."""

    main_pem: str
    epoch: int
    revoked: frozenset[str]
    serial_floor: int


@dataclass(frozen=True)
class Statement:
    """A statement that passed ``validate_statement``."""

    epoch: int
    main_key: str
    revokes: frozenset[str]


@dataclass(frozen=True)
class Extract:
    """What the pre-verify read found. Nothing here is trusted: ``statement`` is an envelope
    that still has to pass ``validate_statement``."""

    statement: dict[str, Any] | None
    field_present: bool
    schema_version: str | None


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _json_object(raw: bytes | str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def decode(document: bytes) -> Extract:
    """Pull the rotation envelope and the top-level schema tag out of a document that has not been
    verified yet. Oversize input is not parsed at all. Any failure means "no statement"."""
    if len(document) > PRE_VERIFY_LIMIT:
        return Extract(None, False, None)
    top = _json_object(document)
    if top is None:
        return Extract(None, False, None)
    schema = top.get("schema_version")
    tag = schema if isinstance(schema, str) else None
    field = top.get("key_rotation")
    envelope = None
    if isinstance(field, str):
        try:
            raw = base64.b64decode(field, validate=True)
        except (binascii.Error, ValueError):
            raw = None
        envelope = _json_object(raw) if raw is not None else None
    return Extract(envelope, "key_rotation" in top, tag)


def _refuse_if(failed: bool, code: TrustCode) -> None:
    if failed:
        raise TrustRefusal(code)


def _fields_ok(payload: dict[str, Any], backup_pem: str) -> Statement | None:
    epoch, revokes, main = payload.get("epoch"), payload.get("revokes"), payload.get("main_key")
    if not _is_int(epoch) or epoch < 2:
        return None
    if not isinstance(revokes, list) or not revokes:
        return None
    if not all(isinstance(f, str) and signing.FINGERPRINT.fullmatch(f) for f in revokes):
        return None
    if not isinstance(main, str):
        return None
    try:
        main_fp = signing.fingerprint(main)
        backup_fp = signing.fingerprint(backup_pem)
    except ValueError:
        return None
    if main_fp == backup_fp or main_fp in revokes:
        return None
    return Statement(epoch, main, frozenset(revokes))


def validate_statement(envelope: dict[str, Any], *, backup_pem: str) -> Statement:
    """The one statement check, used by the runtime and the build host. The envelope must be
    signed by ``backup_pem`` (never by the key it embeds), carry the v1 schema, and name a new
    main key that is not the backup key and is not revoked by the same statement."""
    payload = envelope.get("payload")
    schema = payload.get("schema_version") if isinstance(payload, dict) else None
    if isinstance(schema, str) and schema != STATEMENT_SCHEMA:
        raise UnknownFormat(UnknownFormat.STATEMENT)
    verified = signing.verify_envelope(
        envelope, expected_public_pem=backup_pem, schema_version=STATEMENT_SCHEMA
    )
    statement = _fields_ok(payload, backup_pem) if verified and isinstance(payload, dict) else None
    if statement is None:
        raise TrustRefusal(TrustCode.ROTATION_INVALID)
    return statement


def require_pinned_key() -> None:
    """Raise ``NoPinnedKeyError`` when this build pins no main key. For a caller that must refuse
    before it touches the network; the key itself is picked only by the resolver and ``local_key``."""
    release_key.pinned_public_pem()


def _backup_or_none() -> str | None:
    try:
        return release_key.pinned_backup_pem()
    except release_key.NoPinnedKeyError:
        return None


def _with_statement(
    found: Extract, state: trust_state.TrustState, backup_pem: str | None
) -> tuple[str, int, frozenset[str]]:
    """Step 2: the candidate main key, epoch and revoked set when a statement is present."""
    if backup_pem is None:
        raise TrustRefusal(TrustCode.ROTATION_UNAVAILABLE)
    statement = validate_statement(found.statement or {}, backup_pem=backup_pem)
    _refuse_if(statement.epoch < state.epoch, TrustCode.ROTATION_REPLAYED)
    _refuse_if(
        statement.epoch == state.epoch
        and signing.fingerprint_or_none(statement.main_key)
        != signing.fingerprint_or_none(state.main_key),
        TrustCode.ROTATION_INVALID,
    )
    _refuse_if(signing.fingerprint(statement.main_key) in state.revoked, TrustCode.KEY_REVOKED)
    return statement.main_key, statement.epoch, state.revoked | statement.revokes


def _signature_failure(
    found: Extract, data: bytes, signature_b64: str, pinned: str, revoked: frozenset[str]
) -> TrustRefusal | UnknownFormat:
    """Pick the refusal for a document that did not verify. Never accepts anything."""
    tag = found.schema_version
    if tag is not None and tag.startswith(DOCUMENT_SCHEMA_PREFIX) and tag != DOCUMENT_SCHEMA_V1:
        return UnknownFormat(UnknownFormat.DOCUMENT)
    pinned_revoked = signing.fingerprint_or_none(pinned) in revoked
    if pinned_revoked and signing.verify_detached(data, signature_b64, expected_public_pem=pinned):
        return TrustRefusal(TrustCode.KEY_REVOKED)
    return TrustRefusal(TrustCode.SIGNATURE_INVALID)


def resolve_main_key(document: bytes, signature_b64: str, home: Path) -> TrustDecision:
    """Decide which main key verifies ``document`` and verify it. Reads the pins and the trust
    state of ``home``; writes nothing. Raises ``TrustRefusal``, or ``NoPinnedKeyError`` when this
    build pins no main key. Callers run it again under the install lock before they record."""
    return resolve_for_state(document, signature_b64, trust_state.read_trust_state(home))


def resolve_for_state(
    document: bytes, signature_b64: str, state: trust_state.TrustState
) -> TrustDecision:
    """``resolve_main_key`` against a state the caller already holds. `first_install` uses it to
    resolve against an empty state when it recovers an unreadable ``trust_state.json``."""
    pinned = release_key.pinned_public_pem()
    found = decode(document)
    if found.statement is not None:
        pem, epoch, revoked = _with_statement(found, state, _backup_or_none())
    else:
        pem = _stored_or_pinned(state, pinned)
        epoch, revoked = state.epoch, state.revoked
    fp = signing.fingerprint_or_none(pem)
    _refuse_if(fp is None, TrustCode.SIGNATURE_INVALID)
    _refuse_if(fp in revoked, TrustCode.KEY_REVOKED)
    if not signing.verify_detached(document, signature_b64, expected_public_pem=pem):
        raise _signature_failure(found, document, signature_b64, pinned, revoked)
    # A verified document the pre-verify read did not parse (over the cap) or whose field it could
    # not decode is a release-tool fault; writers stay under half the cap, so fail closed.
    oversize = len(document) > PRE_VERIFY_LIMIT
    _refuse_if(
        oversize or (found.field_present and found.statement is None), TrustCode.ROTATION_INVALID
    )
    return TrustDecision(pem, epoch, revoked, state.serial if epoch == state.epoch else 0)


def proved_without_state(document: bytes, decision: TrustDecision) -> bool:
    """For recovery from an unreadable state file, which leaves no stored revocations to lean on:
    true when the build alone proves the key. That is the pinned main key on a document with no
    statement, or a statement the pinned backup key signed (``resolve_for_state`` checked it).
    Never a key that only an empty state would allow."""
    if decode(document).statement is not None:
        return decision.epoch > 1
    return decision.epoch == 1 and decision.main_pem == release_key.pinned_public_pem()


def pin_is_revoked(state: trust_state.TrustState) -> bool:
    """True when this build's pinned main key is one the state has revoked. Raises
    ``NoPinnedKeyError`` when the build pins none. The offline replace path has no document to
    resolve, so `first_install` asks this before it places anything."""
    return signing.fingerprint_or_none(release_key.pinned_public_pem()) in state.revoked


def _stored_or_pinned(state: trust_state.TrustState, pinned: str) -> str:
    """The key a document or slice without a statement is verified with."""
    return state.main_key if state.epoch > 1 and state.main_key else pinned


def local_key(home: Path, verify: Callable[[str], bool]) -> str:
    """The key a retained local runtime is verified with. ``verify`` takes a public key PEM and
    says whether the runtime's signature checks under it. Returns the stored main key after a
    rotation, else the pinned key. When that fails: a slot signed by this runtime's own revoked
    pin is ``KEY_REVOKED``; after a rotation any other failure is ``ROLLBACK_KEY_ROTATED``; with
    no rotation it is ``SIGNATURE_INVALID``."""
    pinned = release_key.pinned_public_pem()
    state = trust_state.read_trust_state(home)
    pem = _stored_or_pinned(state, pinned)
    if verify(pem):
        return pem
    if signing.fingerprint_or_none(pinned) in state.revoked and verify(pinned):
        raise TrustRefusal(TrustCode.KEY_REVOKED)
    raise TrustRefusal(
        TrustCode.ROLLBACK_KEY_ROTATED if state.epoch > 1 else TrustCode.SIGNATURE_INVALID
    )


def _canonical_envelope(raw: bytes) -> dict[str, Any]:
    """The committed envelope, which must be exactly the canonical bytes a signer writes."""
    envelope = _json_object(raw) if len(raw) <= PRE_VERIFY_LIMIT else None
    if envelope is None or signing.canonical_bytes(envelope) != raw:
        raise TrustRefusal(TrustCode.ROTATION_INVALID)
    return envelope


def _wire_form(raw: bytes) -> str:
    """The base64 text of the statement bytes, as a document carries it."""
    return base64.b64encode(raw).decode("ascii")


def statement_path() -> Path:
    """Where the committed statement lives (the signer writes it, `committed_statement` reads it)."""
    return _STATEMENT_FILE


def committed_statement_bytes() -> bytes | None:
    """The committed statement file's raw bytes, or None when no rotation has happened. The one
    place that decides a missing file means no statement."""
    try:
        return _STATEMENT_FILE.read_bytes()
    except FileNotFoundError:
        return None


def committed_previous(backup_pem: str) -> Statement | None:
    """The committed statement as a checked ``Statement`` against ``backup_pem``, or None when no
    rotation has happened. Raises ``TrustRefusal`` when the file does not validate."""
    raw = committed_statement_bytes()
    if raw is None:
        return None
    return validate_statement(_canonical_envelope(raw), backup_pem=backup_pem)


def committed_statement() -> str | None:
    """The statement committed beside the pins, as the base64 string a document carries, or None
    when no rotation has happened. Checked against the pinned backup key on every call, so a
    document is never built around a statement that clients would refuse."""
    raw = committed_statement_bytes()
    if raw is None:
        return None
    backup = _backup_or_none()
    if backup is None:
        raise TrustRefusal(TrustCode.ROTATION_UNAVAILABLE)
    validate_statement(_canonical_envelope(raw), backup_pem=backup)
    return _wire_form(raw)


def _pin_problems(main_fp: str, backup_text: str, revoked: frozenset[str]) -> list[str]:
    if release_key.BACKUP_PLACEHOLDER_MARKER in backup_text:
        return ["the backup key is still the placeholder"]
    backup_fp = signing.fingerprint_or_none(backup_text)
    if backup_fp is None:
        return ["the backup key is not an Ed25519 public key"]
    problems = []
    if backup_fp == main_fp:
        problems.append("the backup key equals the main key")
    if backup_fp in revoked:
        problems.append("the backup key is revoked by the committed statement")
    return problems


def check_release_pins(main_text: str, backup_text: str, statement: bytes | None) -> list[str]:
    """What is wrong with a release's pins, one fixed line per problem and no key text. A main
    pin that is still the placeholder (a dev checkout) is not checked. ``statement`` is the
    committed statement file's bytes, or None when no rotation has happened."""
    if release_key.PLACEHOLDER_MARKER in main_text:
        return []
    main_fp = signing.fingerprint_or_none(main_text)
    if main_fp is None:
        return ["the main key is not an Ed25519 public key"]
    problems: list[str] = []
    revoked: frozenset[str] = frozenset()
    if statement is not None:
        try:
            checked = validate_statement(_canonical_envelope(statement), backup_pem=backup_text)
        except (TrustRefusal, ValueError):
            problems.append("the committed rotation statement does not validate")
        else:
            revoked = checked.revokes
            if signing.fingerprint(checked.main_key) != main_fp:
                problems.append("the committed rotation statement names another main key")
    return problems + _pin_problems(main_fp, backup_text, revoked)


# One fixed line per refusal of the signer. No key text ever reaches one.
ROTATION_PLACEHOLDER = "rotation: the main key is still the placeholder"
ROTATION_STALE = "rotation: the committed statement does not name the committed main key"
ROTATION_EPOCH = "rotation: the epoch must be one above the committed statement"
ROTATION_NO_OUTGOING = "rotation: the revoke list must include the current main key"
ROTATION_INVALID = "rotation: the new statement does not validate"
ROTATION_BAD_REVOKE = "rotation: a revoke key could not be read"
ROTATION_NOT_BACKUP_SIGNED = (
    "rotation: the committed statement is not signed by the pinned backup key"
)


def next_statement(
    previous: Statement | None,
    outgoing_main_pem: str,
    new_main_pem: str,
    epoch: int,
    revoke_pems: list[str],
    issued: str,
) -> dict[str, Any] | list[str]:
    """The one successor rule of the signer: the payload to sign, or the fixed problem lines.
    ``previous`` is the committed statement or None. The caller signs the payload and runs
    ``validate_statement`` on the result (the last rule: it refuses a new main key equal to the
    backup key or to any revoked key)."""
    outgoing = signing.fingerprint_or_none(outgoing_main_pem)
    if outgoing is None or release_key.PLACEHOLDER_MARKER in outgoing_main_pem:
        return [ROTATION_PLACEHOLDER]
    if previous is not None and signing.fingerprint_or_none(previous.main_key) != outgoing:
        return [ROTATION_STALE]
    if epoch != (previous.epoch + 1 if previous is not None else 2):
        return [ROTATION_EPOCH]
    given = {signing.fingerprint_or_none(pem) for pem in revoke_pems}
    if outgoing not in given:
        return [ROTATION_NO_OUTGOING]
    carried = previous.revokes if previous is not None else frozenset()
    revokes = sorted(carried | {fp for fp in given if fp is not None})
    return {
        "schema_version": STATEMENT_SCHEMA,
        "epoch": epoch,
        "main_key": new_main_pem,
        "revokes": revokes,
        "issued": issued,
    }
