"""UK2c interrupted states and the lost backup key.

AT-UK3-2: the signer gate fails closed when the signing key and the committed pin disagree.
AT-UK3-3: C-V1-4, a lost backup key on a home that is already at epoch 2. The replacement installer
(`first_install --replace`, the helper `install.sh` calls) takes the new main key K3 only through a
statement signed by the new backup key B2 whose predecessor is proved with the old backup key B.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import sign_release

from decoy.distribution import first_install, layout, signing, trust_state
from decoy.distribution.errors import TrustCode
from tests.conftest import ReleasePins, public_pem
from tests.e2e.key_rotation.conftest import Client, Rig, encrypted_pem, plain_pem
from tests.unit.distribution._channel import DOC_URL, fp

POSIX_ONLY = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="no install lock on Windows until WIN-FEAS CW1"
)
SETTINGS = b'{"theme":"dark"}\n'
NOT_SIGNED = "rotation: the committed statement is not signed by the pinned backup key"


# ------------------------------------------------------------------------------- AT-UK3-2
@pytest.fixture
def gate(
    release_pins: ReleasePins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ReleasePins, Path]:
    """`sign --assert-published` compares with the pin file the signer reads (not the runtime's)."""
    monkeypatch.setattr(sign_release, "_PUBLIC_KEY_FILE", release_pins.main_file)
    target = tmp_path / "artifact.bin"
    target.write_bytes(b"release bytes")
    return release_pins, target


def _sign(monkeypatch: pytest.MonkeyPatch, key: Ed25519PrivateKey, target: Path) -> int:
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", plain_pem(key).decode("ascii"))
    return sign_release.main(["sign", "--assert-published", str(target)])


def test_the_signer_refuses_when_the_store_is_ahead_of_the_pin(
    gate, monkeypatch: pytest.MonkeyPatch
) -> None:
    pins, target = gate  # pin K1, signing variable K2
    assert _sign(monkeypatch, pins.k2, target) == 2
    assert not target.with_name(target.name + ".sig").exists()


def test_the_signer_refuses_when_the_store_is_behind_the_pin(
    gate, monkeypatch: pytest.MonkeyPatch
) -> None:
    pins, target = gate
    pins.main_file.write_text(public_pem(pins.k2), encoding="utf-8")  # pin K2, signing variable K1
    assert _sign(monkeypatch, pins.k1, target) == 2
    assert not target.with_name(target.name + ".sig").exists()


def test_the_signer_signs_when_the_pin_and_the_store_agree(
    gate, monkeypatch: pytest.MonkeyPatch
) -> None:
    pins, target = gate
    pins.main_file.write_text(public_pem(pins.k2), encoding="utf-8")
    assert _sign(monkeypatch, pins.k2, target) == 0
    sig = target.with_name(target.name + ".sig").read_text(encoding="ascii").strip()
    assert signing.verify_detached(
        target.read_bytes(), sig, expected_public_pem=public_pem(pins.k2)
    )


# ------------------------------------------------------------------------------- AT-UK3-3
def _existing_home(client: Client, rig: Rig) -> None:
    """A home at epoch 2: main K2, K1 revoked, an installed runtime and a settings file."""
    home = client.channel.home
    slot = layout.version_dir("0.1.0", home)
    slot.mkdir(parents=True)
    (slot / "decoy").write_text("#!/bin/sh\n")
    layout.atomic_point_current_at("0.1.0", home)
    (home / "settings.json").write_bytes(SETTINGS)
    decision = trust_state.Decision(public_pem(rig.pins.k2), 2, frozenset({fp(rig.pins.k1)}))
    trust_state.write_trust_state(home, decision, latest="1.0.0", document_serial=5)


def _snapshot(client: Client) -> tuple[bytes | None, str | None, bytes]:
    home = client.channel.home
    return (*client.channel.snapshot(), (home / "settings.json").read_bytes())


def _replace(rig: Rig, client: Client, version: str) -> int:
    """`first_install --replace` over the document the publisher serves now."""
    channel = rig.use(client)
    work = rig.tmp / f"replace-{version}-{len(list(rig.tmp.glob('replace-*')))}"
    bundle = work / f"decoy-{version}-linux-x86_64"
    bundle.mkdir(parents=True)
    (bundle / "decoy").write_text("#!/bin/sh\n")
    doc, sig = work / "doc.json", work / "doc.json.sig"
    doc.write_bytes(rig.publisher.served[DOC_URL])
    sig.write_bytes(rig.publisher.served[DOC_URL + ".sig"])
    layout.versions_dir(channel.home).mkdir(parents=True, exist_ok=True)
    return first_install.main(["--replace", str(bundle), version, str(doc), str(sig)])


@POSIX_ONLY
def test_a_lost_backup_key_is_replaced_through_a_chained_statement(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    pins = rig.pins
    b2 = Ed25519PrivateKey.generate()
    b_pub = rig.pub("B.pub", pins.b)
    b2_enc = rig.tmp / "B2.enc"
    b2_enc.write_bytes(encrypted_pem(b2))

    # The committed tree is at epoch 2: main pin K2 and the statement the old backup key signed.
    assert rig.rotate(pins.k2, 2) == 0
    rig.commit_main_pin(pins.k2)
    k2_pin = rig.tmp / "K2-pin.pem"
    k2_pin.write_text(public_pem(pins.k2), encoding="utf-8")
    home = rig.client("home", pins.k2)
    _existing_home(home, rig)
    old = rig.runtime(home, pins.k2, pins.b, "old")  # an epoch-2 build: pins K2 and B

    # The backup key is lost: the new backup pin is B2, in the release tree and in the new build.
    pins.backup_file.write_text(public_pem(b2), encoding="utf-8")
    new = rig.runtime(home, pins.k3, b2, "new")  # the replacement installer and runtime

    # (c) Without the previous backup key the committed statement does not validate.
    assert rig.rotate(pins.k3, 3, backup=b2_enc, revoke=[k2_pin]) == 1
    assert capsys.readouterr().err.strip() == NOT_SIGNED

    # (a) Guard: a K3-signed document with no statement is refused and the home is untouched.
    statement_file = pins.statement_file
    kept = statement_file.read_bytes()
    statement_file.unlink()  # the document builder would otherwise embed the epoch-2 statement
    rig.publish(pins.k3, version="99.0.0", serial=6)
    statement_file.write_bytes(kept)
    before = _snapshot(home)
    capsys.readouterr()
    assert _replace(rig, new, "99.0.0") == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (upgrade_signature_invalid)\n"
    assert _snapshot(home) == before

    # (b) The chained statement: signed by B2, with B vouching for the committed predecessor.
    argv = ["--previous-backup-pub", str(b_pub)]
    assert rig.rotate(pins.k3, 3, backup=b2_enc, revoke=[k2_pin], extra=argv) == 0
    rig.commit_main_pin(pins.k3)
    rig.publish(pins.k3, version="99.0.0", serial=6)

    # (d) The old runtime (pins K2 and B) cannot follow the replaced backup key and writes nothing.
    before = _snapshot(home)
    assert rig.error(old)["code"] == TrustCode.ROTATION_INVALID.value
    assert _snapshot(home) == before

    # The replacement installer pins K3 and B2 and installs.
    assert _replace(rig, new, "99.0.0") == 0, capsys.readouterr().err
    state = home.channel.state()
    assert state.epoch == 3
    assert state.main_key == public_pem(pins.k3)
    assert state.revoked == frozenset({fp(pins.k1), fp(pins.k2)})
    assert (home.channel.home / "settings.json").read_bytes() == SETTINGS
