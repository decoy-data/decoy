"""The rotation statement, its one validator and the one key resolver
(`decoy.distribution.key_rotation`), plus `version_document`'s unknown-format error, download page
constant, committed-statement embed and size cap.

Acceptance rows AT-UK1-4, 5, 6, 15, 27, 30 and 33 of the UPGRADE-KEY plan, and the resolver rules
the install paths build on. Real Ed25519 keys and real signatures throughout; no verifier is
mocked. The shared `release_pins` fixture patches the module-level pin paths.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tests.conftest import ReleasePins, public_pem

from decoy.distribution import errors, release_key, signing, trust_state
from decoy.distribution import key_rotation as kr
from decoy.distribution import version_document as vd
from decoy.distribution.errors import TrustCode

_SCHEMA = "cli-key-rotation/v1"
_DOC_SCHEMA = "cli-version-document/v1"
_FUTURE = "2999-01-01T00:00:00Z"
_CAP = 64 * 1024
_PEM_HEAD = "-----BEGIN PUBLIC KEY-----\n"
_PEM_TAIL = "\n-----END PUBLIC KEY-----\n"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _fp(key: Ed25519PrivateKey) -> str:
    return signing.fingerprint(public_pem(key))


def _placeholder_pem(marker: str) -> str:
    return _PEM_HEAD + marker + _PEM_TAIL


def _envelope(
    signer: Ed25519PrivateKey, payload: dict[str, Any], *, embed: Ed25519PrivateKey | None = None
) -> dict[str, Any]:
    return {
        "alg": signing.SIGNATURE_ALG,
        "payload": payload,
        "signature": _b64(signer.sign(signing.canonical_bytes(payload))),
        "public_key": public_pem(embed or signer),
    }


def _payload(pins: ReleasePins, **over: object) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": _SCHEMA,
        "epoch": 2,
        "main_key": public_pem(pins.k2),
        "revokes": [_fp(pins.k1)],
        "issued": "2027-03-01T00:00:00Z",
    }
    payload.update(over)
    return payload


def _field(envelope: dict[str, Any]) -> str:
    """The wire form of a statement: base64 of its canonical envelope bytes."""
    return _b64(signing.canonical_bytes(envelope))


def _document(signer: Ed25519PrivateKey, **fields: object) -> tuple[bytes, str]:
    payload = {"schema_version": _DOC_SCHEMA, "serial": 5, "expires": _FUTURE, **fields}
    data = signing.canonical_bytes(payload)
    return data, _b64(signer.sign(data))


def _record(home: Path, *, epoch: int, main: Ed25519PrivateKey, revoked: list, serial: int) -> None:
    """Put the install into a recorded state through the one writer."""
    decision = SimpleNamespace(
        main_pem=public_pem(main), epoch=epoch, revoked=frozenset(_fp(k) for k in revoked)
    )
    trust_state.write_trust_state(home, decision, latest="1.0.0", document_serial=serial)


def _refusal(data: bytes, sig: str, home: Path) -> kr.TrustRefusal:
    with pytest.raises(kr.TrustRefusal) as info:
        kr.resolve_main_key(data, sig, home)
    exc = info.value
    assert exc.__cause__ is None and exc.__context__ is None
    assert isinstance(exc, errors.InstallError)
    assert str(exc) == f"refusing ({exc.code.value})"  # fixed text, no document value
    return exc


def _unknown_format(data: bytes, sig: str, home: Path) -> errors.UnknownFormat:
    with pytest.raises(errors.UnknownFormat) as info:
        kr.resolve_main_key(data, sig, home)
    exc = info.value
    assert exc.__cause__ is None and exc.__context__ is None
    assert exc.code is TrustCode.FORMAT_UNKNOWN
    return exc


def _snapshot(home: Path) -> list[tuple[str, bytes]]:
    return sorted(
        (str(p.relative_to(home)), p.read_bytes()) for p in home.rglob("*") if p.is_file()
    )


# ---------------------------------------------------------------- the reason-code registry
def test_the_trust_codes_are_the_seven_planned_values():
    assert {code.value for code in TrustCode} == {
        "upgrade_signature_invalid",
        "upgrade_key_revoked",
        "upgrade_rotation_invalid",
        "upgrade_rotation_replayed",
        "upgrade_rotation_unavailable",
        "upgrade_format_unknown",
        "upgrade_rollback_key_rotated",
    }


# ---------------------------------------------------------------- resolve: accepted paths
def test_no_statement_resolves_to_the_pinned_key(release_pins, tmp_path):
    data, sig = _document(release_pins.k1)
    decision = kr.resolve_main_key(data, sig, tmp_path / "home")
    assert decision == kr.TrustDecision(
        release_pins.pem(release_pins.k1), 1, frozenset(), serial_floor=0
    )


def test_a_valid_statement_moves_trust_to_the_new_key_and_resets_the_serial_floor(
    release_pins, tmp_path
):
    home = tmp_path / "home"
    _record(home, epoch=1, main=release_pins.k1, revoked=[], serial=2**53)
    statement = _envelope(release_pins.b, _payload(release_pins))
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    decision = kr.resolve_main_key(data, sig, home)
    assert decision.main_pem == release_pins.pem(release_pins.k2)
    assert decision.epoch == 2
    assert decision.revoked == frozenset({_fp(release_pins.k1)})
    assert decision.serial_floor == 0  # a leaked K1's high serial must not block K2


def test_a_pinned_k2_build_accepts_a_statement_that_names_its_own_key(release_pins, tmp_path):
    release_pins.main_file.write_text(release_pins.pem(release_pins.k2), encoding="utf-8")
    statement = _envelope(release_pins.b, _payload(release_pins))
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    decision = kr.resolve_main_key(data, sig, tmp_path / "home")
    assert (decision.main_pem, decision.epoch) == (release_pins.pem(release_pins.k2), 2)


def test_the_stored_main_key_is_used_when_a_document_carries_no_statement(release_pins, tmp_path):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=9)
    data, sig = _document(release_pins.k2)
    decision = kr.resolve_main_key(data, sig, home)
    assert decision.main_pem == release_pins.pem(release_pins.k2)
    assert (decision.epoch, decision.serial_floor) == (2, 9)
    assert decision.revoked == frozenset({_fp(release_pins.k1)})


# ---------------------------------------------------------------- AT-UK1-4: who may sign it
def _by_k1(p):
    return _envelope(p.k1, _payload(p))


def _by_k2(p):
    return _envelope(p.k2, _payload(p))


def _by_unrelated(p):
    return _envelope(Ed25519PrivateKey.generate(), _payload(p))


def _forged_with_backup_embedded(p):
    return _envelope(Ed25519PrivateKey.generate(), _payload(p), embed=p.b)


def _backup_signed_other_key_embedded(p):
    return _envelope(p.b, _payload(p), embed=p.k2)


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(_by_k1, id="signed by K1"),
        pytest.param(_by_k2, id="signed by K2"),
        pytest.param(_by_unrelated, id="signed by an unrelated key"),
        pytest.param(_forged_with_backup_embedded, id="backup key embedded, forged signature"),
        pytest.param(_backup_signed_other_key_embedded, id="signed by backup, other key embedded"),
    ],
)
def test_a_statement_not_signed_by_the_pinned_backup_key_is_refused(release_pins, tmp_path, make):
    home = tmp_path / "home"
    data, sig = _document(release_pins.k2, key_rotation=_field(make(release_pins)))
    assert _refusal(data, sig, home).code is TrustCode.ROTATION_INVALID
    assert not home.exists()  # nothing written


# ---------------------------------------------------------------- AT-UK1-5: what it may say
_BAD_PAYLOADS: dict[str, Callable[[ReleasePins], dict[str, Any]]] = {
    "main key is the backup key": lambda p: _payload(p, main_key=p.pem(p.b)),
    "main key revoked by the same statement": lambda p: _payload(p, revokes=[_fp(p.k1), _fp(p.k2)]),
    "empty revokes": lambda p: _payload(p, revokes=[]),
    "epoch 1": lambda p: _payload(p, epoch=1),
    "epoch true": lambda p: _payload(p, epoch=True),
    "epoch as a string": lambda p: _payload(p, epoch="2"),
    "epoch as a float": lambda p: _payload(p, epoch=2.0),
    "fingerprint plus newline": lambda p: _payload(p, revokes=[_fp(p.k1) + "\n"]),
    "upper-case fingerprint": lambda p: _payload(p, revokes=[_fp(p.k1).upper()]),
    "short fingerprint": lambda p: _payload(p, revokes=[_fp(p.k1)[:-1]]),
    "revokes is a string": lambda p: _payload(p, revokes=_fp(p.k1)),
    "revokes holds a number": lambda p: _payload(p, revokes=[1]),
    "main key is not a PEM": lambda p: _payload(p, main_key="junk"),
    "main key is not a string": lambda p: _payload(p, main_key=7),
    "no schema_version": lambda p: {k: v for k, v in _payload(p).items() if k != "schema_version"},
    "schema_version is a number": lambda p: _payload(p, schema_version=1),
}


@pytest.mark.parametrize("name", list(_BAD_PAYLOADS))
def test_a_statement_with_a_bad_payload_is_refused(release_pins, tmp_path, name):
    home = tmp_path / "home"
    statement = _envelope(release_pins.b, _BAD_PAYLOADS[name](release_pins))
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    assert _refusal(data, sig, home).code is TrustCode.ROTATION_INVALID
    assert not home.exists()


@pytest.mark.parametrize(
    "bad", [{"alg": "ed25519", "payload": "x"}, {}, {"payload": None}], ids=["str", "empty", "none"]
)
def test_a_statement_with_a_broken_envelope_is_refused(release_pins, tmp_path, bad):
    data, sig = _document(release_pins.k2, key_rotation=_field(bad))
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.ROTATION_INVALID


def test_extra_payload_fields_are_ignored(release_pins, tmp_path):
    statement = _envelope(release_pins.b, _payload(release_pins, note="hello"))
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    assert kr.resolve_main_key(data, sig, tmp_path / "home").epoch == 2


def test_validate_statement_returns_the_checked_fields(release_pins):
    statement = kr.validate_statement(
        _envelope(release_pins.b, _payload(release_pins)),
        backup_pem=release_pins.pem(release_pins.b),
    )
    assert statement.epoch == 2
    assert statement.main_key == release_pins.pem(release_pins.k2)
    assert statement.revokes == frozenset({_fp(release_pins.k1)})


# ---------------------------------------------------------------- AT-UK1-6: epochs
def test_a_lower_epoch_is_a_replay_and_the_stored_epoch_naming_the_stored_key_is_accepted(
    release_pins, tmp_path
):
    pins = release_pins
    home = tmp_path / "home"
    _record(home, epoch=3, main=pins.k3, revoked=[pins.k1, pins.k2], serial=7)
    replay = _envelope(pins.b, _payload(pins, epoch=2))
    data, sig = _document(pins.k2, key_rotation=_field(replay))
    before = _snapshot(home)
    assert _refusal(data, sig, home).code is TrustCode.ROTATION_REPLAYED
    assert _snapshot(home) == before

    current = _envelope(
        pins.b,
        _payload(pins, epoch=3, main_key=pins.pem(pins.k3), revokes=[_fp(pins.k1), _fp(pins.k2)]),
    )
    data, sig = _document(pins.k3, key_rotation=_field(current))
    decision = kr.resolve_main_key(data, sig, home)
    assert (decision.epoch, decision.serial_floor) == (3, 7)  # the same epoch keeps its floor


def test_an_equal_epoch_naming_the_stored_key_in_another_pem_encoding_is_accepted(
    release_pins, tmp_path
):
    pins = release_pins
    home = tmp_path / "home"
    _record(home, epoch=2, main=pins.k2, revoked=[pins.k1], serial=3)
    crlf = pins.pem(pins.k2).replace("\n", "\r\n")
    same = _envelope(pins.b, _payload(pins, main_key=crlf))
    data, sig = _document(pins.k2, key_rotation=_field(same))
    assert kr.resolve_main_key(data, sig, home).epoch == 2


def test_an_equal_epoch_that_names_another_main_key_is_refused(release_pins, tmp_path):
    pins = release_pins
    home = tmp_path / "home"
    _record(home, epoch=2, main=pins.k2, revoked=[pins.k1], serial=3)
    other = _envelope(pins.b, _payload(pins, main_key=pins.pem(pins.k3)))
    data, sig = _document(pins.k3, key_rotation=_field(other))
    assert _refusal(data, sig, home).code is TrustCode.ROTATION_INVALID


def test_a_statement_naming_an_already_revoked_key_is_refused(release_pins, tmp_path):
    pins = release_pins
    home = tmp_path / "home"
    _record(home, epoch=2, main=pins.k2, revoked=[pins.k1], serial=3)
    back = _envelope(
        pins.b, _payload(pins, epoch=3, main_key=pins.pem(pins.k1), revokes=[_fp(pins.k2)])
    )
    data, sig = _document(pins.k1, key_rotation=_field(back))
    assert _refusal(data, sig, home).code is TrustCode.KEY_REVOKED


# ---------------------------------------------------------------- unavailable and unknown format
def test_a_statement_with_a_placeholder_backup_pin_is_refused_unavailable(release_pins, tmp_path):
    release_pins.backup_file.write_text(
        _placeholder_pem(release_key.BACKUP_PLACEHOLDER_MARKER), encoding="utf-8"
    )
    statement = _envelope(release_pins.b, _payload(release_pins))
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.ROTATION_UNAVAILABLE
    plain, plain_sig = _document(release_pins.k1)  # no statement: upgrades as before
    assert kr.resolve_main_key(plain, plain_sig, tmp_path / "home").epoch == 1


def test_an_unknown_statement_schema_is_refused_as_an_unknown_format(release_pins, tmp_path):
    statement = _envelope(
        release_pins.b, _payload(release_pins, schema_version="cli-key-rotation/v2")
    )
    data, sig = _document(release_pins.k2, key_rotation=_field(statement))
    exc = _unknown_format(data, sig, tmp_path / "home")
    assert str(exc) == "rotation statement format is not supported by this decoy"


def test_an_unknown_document_schema_with_a_bad_signature_is_an_unknown_format(
    release_pins, tmp_path
):
    data, _ = _document(release_pins.k1, schema_version="cli-version-document/v2")
    bad_sig = _b64(release_pins.k3.sign(data))
    exc = _unknown_format(data, bad_sig, tmp_path / "home")
    assert str(exc) == "version document format is not supported by this decoy"


def test_a_foreign_schema_with_a_bad_signature_is_only_a_bad_signature(release_pins, tmp_path):
    data, _ = _document(release_pins.k1, schema_version="something-else/v2")
    bad_sig = _b64(release_pins.k3.sign(data))
    assert _refusal(data, bad_sig, tmp_path / "home").code is TrustCode.SIGNATURE_INVALID


# ---------------------------------------------------------------- the signature diagnosis
def test_a_revoked_pinned_key_is_named_when_its_signature_verifies(release_pins, tmp_path):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=3)
    data, sig = _document(release_pins.k1, serial=99)
    assert _refusal(data, sig, home).code is TrustCode.KEY_REVOKED


def test_a_k1_document_that_carries_a_statement_revoking_k1_is_refused_as_revoked(
    release_pins, tmp_path
):
    statement = _envelope(release_pins.b, _payload(release_pins))
    data, sig = _document(release_pins.k1, key_rotation=_field(statement))
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.KEY_REVOKED


def test_an_unrelated_signature_is_just_a_bad_signature(release_pins, tmp_path):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=3)
    data, sig = _document(release_pins.k3)
    assert _refusal(data, sig, home).code is TrustCode.SIGNATURE_INVALID


def test_a_bad_signature_without_any_rotation_state_is_a_bad_signature(release_pins, tmp_path):
    data, sig = _document(release_pins.k3)
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.SIGNATURE_INVALID


# ---------------------------------------------------------------- AT-UK1-15: the pre-verify parse
@pytest.mark.serial  # builds a 64 KiB buffer; the scanner counts any large allocation as memory use
def test_an_oversize_document_is_never_parsed_before_its_signature_is_checked(
    release_pins, tmp_path, monkeypatch
):
    seen: list[int] = []
    real = json.loads

    def spy(text, *args, **kwargs):
        seen.append(len(text))
        return real(text, *args, **kwargs)

    monkeypatch.setattr(json, "loads", spy)
    big = b'{"key_rotation":"' + b"A" * _CAP + b'"}'
    assert len(big) > _CAP
    exc = _refusal(big, _b64(release_pins.k1.sign(b"other")), tmp_path / "home")
    assert exc.code is TrustCode.SIGNATURE_INVALID
    assert all(n <= _CAP for n in seen)


def test_a_document_of_exactly_the_cap_is_still_read(release_pins, tmp_path):
    statement = _envelope(release_pins.b, _payload(release_pins))
    body = {"schema_version": _DOC_SCHEMA, "key_rotation": _field(statement), "message": ""}
    body["message"] = "x" * (_CAP - len(signing.canonical_bytes(body)))
    data = signing.canonical_bytes(body)
    assert len(data) == _CAP
    sig = _b64(release_pins.k2.sign(data))
    assert kr.resolve_main_key(data, sig, tmp_path / "home").epoch == 2


@pytest.mark.serial  # builds a 64 KiB buffer; the scanner counts any large allocation as memory use
def test_a_verified_document_over_the_cap_is_refused_because_it_was_not_read(
    release_pins, tmp_path
):
    data, sig = _document(release_pins.k1, key_rotation=7, message="x" * _CAP)
    assert len(data) > _CAP
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.ROTATION_INVALID


def test_a_hostile_nesting_depth_is_a_bad_signature_not_a_crash(release_pins, tmp_path):
    deep = b"[" * 10_000 + b"]" * 10_000
    exc = _refusal(deep, _b64(release_pins.k3.sign(deep)), tmp_path / "home")
    assert exc.code is TrustCode.SIGNATURE_INVALID


@pytest.mark.parametrize("raw", [b"", b"\xff\xfe", b"not json", b"[1,2]", b'"x"', b"null"])
def test_a_document_that_is_not_an_object_has_no_statement(release_pins, tmp_path, raw):
    assert kr.decode(raw) == kr.Extract(statement=None, field_present=False, schema_version=None)
    decision = kr.resolve_main_key(raw, _b64(release_pins.k1.sign(raw)), tmp_path / "home")
    assert decision.epoch == 1  # signed by the pinned key, so it resolves as no statement


# ---------------------------------------------------------------- AT-UK1-27: a broken field
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(7, id="number"),
        pytest.param([1], id="list"),
        pytest.param(None, id="null"),
        pytest.param("!!!not base64!!!", id="invalid base64"),
        pytest.param("", id="empty"),
        pytest.param(_b64(b'["x"]'), id="base64 of a list"),
        pytest.param(_b64(b"7"), id="base64 of a number"),
        pytest.param(_b64(b"not json"), id="base64 of text"),
        pytest.param(_b64(b"{"), id="base64 of a truncated object"),
    ],
)
def test_a_signed_document_with_an_undecodable_statement_fails_closed(
    release_pins, tmp_path, value
):
    home = tmp_path / "home"
    data, sig = _document(release_pins.k1, key_rotation=value)
    assert _refusal(data, sig, home).code is TrustCode.ROTATION_INVALID
    assert not home.exists()


def test_an_undecodable_statement_in_a_badly_signed_document_is_only_a_bad_signature(
    release_pins, tmp_path
):
    data, sig = _document(release_pins.k3, key_rotation=7)
    assert _refusal(data, sig, tmp_path / "home").code is TrustCode.SIGNATURE_INVALID


def test_decode_extracts_the_envelope_and_the_top_level_schema(release_pins):
    statement = _envelope(release_pins.b, _payload(release_pins))
    data, _ = _document(release_pins.k2, key_rotation=_field(statement))
    found = kr.decode(data)
    assert found.statement == statement
    assert found.field_present is True
    assert found.schema_version == _DOC_SCHEMA


# ---------------------------------------------------------------- local_key
def _local_refusal(home: Path, verify: Callable[[str], bool]) -> kr.TrustRefusal:
    with pytest.raises(kr.TrustRefusal) as info:
        kr.local_key(home, verify)
    assert info.value.__cause__ is None and info.value.__context__ is None
    return info.value


def test_local_key_is_the_pinned_key_before_any_rotation(release_pins, tmp_path):
    assert kr.local_key(tmp_path / "home", lambda pem: True) == release_pins.pem(release_pins.k1)


def test_local_key_is_the_stored_key_after_a_rotation(release_pins, tmp_path):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=3)
    k2 = release_pins.pem(release_pins.k2)
    assert kr.local_key(home, lambda pem: pem == k2) == k2


def test_a_slot_signed_by_a_revoked_pin_is_named_revoked(release_pins, tmp_path):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=3)
    k1 = release_pins.pem(release_pins.k1)
    assert _local_refusal(home, lambda pem: pem == k1).code is TrustCode.KEY_REVOKED


def test_a_slot_signed_by_neither_key_after_a_rotation_is_a_rotated_rollback(
    release_pins, tmp_path
):
    home = tmp_path / "home"
    _record(home, epoch=2, main=release_pins.k2, revoked=[release_pins.k1], serial=3)
    assert _local_refusal(home, lambda pem: False).code is TrustCode.ROLLBACK_KEY_ROTATED


def test_a_slot_that_fails_before_any_rotation_is_a_bad_signature(release_pins, tmp_path):
    assert _local_refusal(tmp_path / "home", lambda pem: False).code is TrustCode.SIGNATURE_INVALID


def test_local_key_refuses_unreadable_state(release_pins, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "trust_state.json").write_text("{", encoding="utf-8")
    with pytest.raises(errors.InstallError):
        kr.local_key(home, lambda pem: True)


# ---------------------------------------------------------------- AT-UK1-30: the committed statement
def _commit(pins: ReleasePins, envelope: dict[str, Any] | None = None, *, raw: bytes | None = None):
    if raw is None:
        raw = signing.canonical_bytes(envelope or _envelope(pins.b, _payload(pins)))
    pins.statement_file.write_bytes(raw)
    return raw


def _refused_commit() -> TrustCode:
    with pytest.raises(kr.TrustRefusal) as info:
        kr.committed_statement()
    return info.value.code


def test_with_no_committed_file_there_is_no_statement(release_pins):
    assert kr.committed_statement() is None


def test_the_committed_statement_is_the_base64_of_its_bytes(release_pins):
    raw = _commit(release_pins)
    assert kr.committed_statement() == _b64(raw)


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda p: _envelope(p.k1, _payload(p)), id="signed by the wrong key"),
        pytest.param(lambda p: _envelope(p.b, _payload(p, revokes=[])), id="empty revokes"),
    ],
)
def test_a_committed_statement_that_fails_the_check_is_refused(release_pins, make):
    _commit(release_pins, make(release_pins))
    assert _refused_commit() is TrustCode.ROTATION_INVALID


@pytest.mark.parametrize("tail", [b"\n", b" "])
def test_a_committed_statement_that_is_not_canonical_bytes_is_refused(release_pins, tail):
    raw = signing.canonical_bytes(_envelope(release_pins.b, _payload(release_pins)))
    _commit(release_pins, raw=raw + tail)
    assert _refused_commit() is TrustCode.ROTATION_INVALID


def test_a_committed_statement_that_is_not_json_is_refused(release_pins):
    _commit(release_pins, raw=b"\xff not json")
    assert _refused_commit() is TrustCode.ROTATION_INVALID


def test_a_committed_statement_with_a_placeholder_backup_pin_is_refused(release_pins):
    _commit(release_pins)
    release_pins.backup_file.write_text(
        _placeholder_pem(release_key.BACKUP_PLACEHOLDER_MARKER), encoding="utf-8"
    )
    assert _refused_commit() is TrustCode.ROTATION_UNAVAILABLE


def _fields() -> dict[str, Any]:
    return {
        "latest": "1.0.0",
        "min_supported": "1.0.0",
        "artifacts": {},
        "serial": 1,
        "generated": "2027-01-01T00:00:00Z",
        "expires": _FUTURE,
    }


def test_build_document_embeds_the_committed_statement(release_pins):
    raw = _commit(release_pins)
    assert vd.build_document(**_fields())["key_rotation"] == _b64(raw)


def test_build_document_omits_the_field_when_nothing_is_committed(release_pins):
    assert "key_rotation" not in vd.build_document(**_fields())


def test_build_document_has_no_way_to_pass_or_drop_the_statement(release_pins):
    with pytest.raises(TypeError):
        vd.build_document(**_fields(), key_rotation="x")  # type: ignore[call-arg]


def test_build_document_raises_when_the_committed_statement_fails(release_pins):
    _commit(release_pins, _envelope(release_pins.k1, _payload(release_pins)))
    with pytest.raises(kr.TrustRefusal):
        vd.build_document(**_fields())


# ---------------------------------------------------------------- AT-UK1-33: the writer size cap
def test_build_document_accepts_exactly_32_kib_and_refuses_one_byte_more(release_pins):
    limit = 32 * 1024
    assert vd.MAX_DOCUMENT_BYTES == limit
    pad = limit - len(signing.canonical_bytes(vd.build_document(**_fields())))
    ok = vd.build_document(**_fields(), message="x" * pad)
    assert len(signing.canonical_bytes(ok)) == limit
    with pytest.raises(ValueError):
        vd.build_document(**_fields(), message="x" * (pad + 1))


# ---------------------------------------------------------------- vd.UnknownFormat and the page
def test_the_download_page_is_a_site_url():
    assert vd.DOWNLOAD_PAGE_URL == "https://trydecoy.com/download"


def _doc_bytes(schema: object) -> bytes:
    return json.dumps({"schema_version": schema, "serial": 1, "expires": _FUTURE}).encode()


def test_an_unknown_document_schema_raises_unknown_format_with_fixed_text():
    marker = "cli-version-document/v2-SECRET-MARKER"
    with pytest.raises(vd.UnknownFormat) as info:
        vd.parse_document(_doc_bytes(marker))
    assert str(info.value) == "version document format is not supported by this decoy"
    assert marker not in repr(info.value)
    assert isinstance(info.value, ValueError)


@pytest.mark.parametrize("schema", [None, 3, ["x"], {"a": "b"}])
def test_a_missing_or_non_string_schema_is_a_plain_value_error_without_the_value(schema):
    with pytest.raises(ValueError) as info:
        vd.parse_document(_doc_bytes(schema))
    assert not isinstance(info.value, vd.UnknownFormat)
    assert "{" not in str(info.value) and "[" not in str(info.value)


def test_the_v1_schema_still_parses():
    assert vd.parse_document(_doc_bytes(_DOC_SCHEMA))["serial"] == 1


# ---------------------------------------------------------------- check_release_pins
def _statement_bytes(pins: ReleasePins, **over: object) -> bytes:
    return signing.canonical_bytes(_envelope(pins.b, _payload(pins, **over)))


def test_a_consistent_release_set_has_no_problems(release_pins):
    pins = release_pins
    assert kr.check_release_pins(pins.pem(pins.k1), pins.pem(pins.b), None) == []
    assert kr.check_release_pins(pins.pem(pins.k2), pins.pem(pins.b), _statement_bytes(pins)) == []


def test_a_placeholder_main_pin_skips_every_check():
    placeholder = _placeholder_pem(release_key.PLACEHOLDER_MARKER)
    assert kr.check_release_pins(placeholder, "junk", b"junk") == []


@pytest.mark.parametrize(
    "backup",
    [
        pytest.param(_placeholder_pem(release_key.BACKUP_PLACEHOLDER_MARKER), id="placeholder"),
        pytest.param("junk", id="not a key"),
    ],
)
def test_a_real_main_pin_needs_a_real_backup(release_pins, backup):
    main = release_pins.pem(release_pins.k1)
    problems = kr.check_release_pins(main, backup, None)
    assert len(problems) == 1
    assert main not in problems[0]


def test_a_backup_equal_to_the_main_key_is_a_problem(release_pins):
    main = release_pins.pem(release_pins.k1)
    assert len(kr.check_release_pins(main, main, None)) == 1


def test_a_backup_that_is_not_ed25519_is_a_problem(release_pins):
    pem = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode("ascii")
    )
    assert len(kr.check_release_pins(release_pins.pem(release_pins.k1), pem, None)) == 1


def test_a_backup_listed_in_the_committed_revokes_is_a_problem(release_pins):
    pins = release_pins
    statement = _statement_bytes(pins, revokes=[_fp(pins.k1), _fp(pins.b)])
    assert kr.check_release_pins(pins.pem(pins.k2), pins.pem(pins.b), statement)


def test_the_committed_statement_must_name_the_pinned_main_key(release_pins):
    pins = release_pins
    problems = kr.check_release_pins(pins.pem(pins.k3), pins.pem(pins.b), _statement_bytes(pins))
    assert len(problems) == 1


@pytest.mark.parametrize("junk", [b"not json", b"[]", b"", b"{}"])
def test_a_committed_statement_that_does_not_validate_is_a_problem(release_pins, junk):
    pins = release_pins
    problems = kr.check_release_pins(pins.pem(pins.k2), pins.pem(pins.b), junk)
    assert len(problems) == 1
    assert "BEGIN" not in problems[0]


def test_a_statement_signed_by_the_wrong_key_is_a_problem(release_pins):
    pins = release_pins
    bad = signing.canonical_bytes(_envelope(pins.k1, _payload(pins)))
    assert len(kr.check_release_pins(pins.pem(pins.k2), pins.pem(pins.b), bad)) == 1
