"""UK2c interrupted states and the lost backup key.

AT-UK3-2: the signer gate fails closed when the signing key and the committed pin disagree.
AT-UK3-3: C-V1-4, a lost backup key on a home that is already at epoch 2. The replacement installer
(`first_install --replace`, the helper `install.sh` calls) takes the new main key K3 only through a
statement signed by the new backup key B2 whose predecessor is proved with the old backup key B.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import sign_release

from decoy.distribution import layout, signing, trust_state
from decoy.distribution.errors import TrustCode
from tests.conftest import ReleasePins, public_pem
from tests.e2e.key_rotation.conftest import Rig, encrypted_pem, plain_pem
from tests.e2e.test_install_replace import HOST, SETTINGS
from tests.e2e.test_install_replace import Channel as ShellChannel
from tests.unit.distribution._channel import DOC_URL, fp

POSIX_ONLY = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="no install lock on Windows until WIN-FEAS CW1"
)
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
@pytest.fixture
def shell(
    tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch
) -> ShellChannel:
    """The offline shell harness of `test_install_replace.py`: the real `install.sh` under `sh`."""
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    return ShellChannel(tmp_path, release_pins)


def _home_state(home: Path) -> dict[str, object]:
    """Everything a refused run must leave alone: the raw `current` target, the trust state, the
    settings and every file and link of every kept slot."""
    seen: dict[str, object] = {"current": os.readlink(home / "current")}
    for name in (trust_state.TRUST_STATE_FILE, "settings.json"):
        seen[name] = (home / name).read_bytes()
    for path in sorted((home / "versions").rglob("*")):
        rel = path.relative_to(home).as_posix()
        if path.is_symlink():
            seen[rel] = ("link", os.readlink(path))
        elif path.is_file():
            seen[rel] = ("file", path.read_bytes())
        else:
            seen[rel] = ("dir", None)
    return seen


@POSIX_ONLY
@pytest.mark.skipif(
    HOST is None or not (shutil.which("openssl") and shutil.which("curl")),
    reason="needs a supported host target plus openssl and curl",
)
def test_a_lost_backup_key_is_replaced_through_a_chained_statement(
    rig: Rig, shell: ShellChannel, capsys: pytest.CaptureFixture[str]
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

    # The home is at epoch 2 (the fixtures of `test_install_replace.py`).
    shell.existing_home()
    shell.seed_epoch_two()
    home = shell.home
    settings = (home / "settings.json").read_bytes()
    view = rig.client("home", pins.k2, home=home)
    old = rig.runtime(view, pins.k2, pins.b, "old")  # an epoch-2 build: pins K2 and B

    # The backup key is lost: the new backup pin is B2, in the release tree and in the new build.
    pins.backup_file.write_text(public_pem(b2), encoding="utf-8")
    new_pin = rig.runtime(view, pins.k3, b2, "new").main_pin  # the replacement runtime pins K3

    # (c) Without the previous backup key the committed statement does not validate.
    assert rig.rotate(pins.k3, 3, backup=b2_enc, revoke=[k2_pin]) == 1
    assert capsys.readouterr().err.strip() == NOT_SIGNED

    # (a) Guard: a K3-signed document with no statement is refused and the home is untouched.
    statement_file = pins.statement_file
    kept = statement_file.read_bytes()
    statement_file.unlink()  # the document builder would otherwise embed the epoch-2 statement
    shell.publish(pins.k3, version="0.2.0", serial=6)
    statement_file.write_bytes(kept)
    before = _home_state(home)
    refused = shell.install(public_pem(pins.k3), "--replace", main_pin=new_pin)
    assert refused.returncode != 0
    assert "upgrade_signature_invalid" in refused.stderr
    assert _home_state(home) == before

    # (b) The chained statement: signed by B2, with B vouching for the committed predecessor.
    argv = ["--previous-backup-pub", str(b_pub)]
    assert rig.rotate(pins.k3, 3, backup=b2_enc, revoke=[k2_pin], extra=argv) == 0
    rig.commit_main_pin(pins.k3)
    shell.publish(pins.k3, version="0.2.0", serial=6)

    # (d) The old runtime (pins K2 and B) cannot follow the replaced backup key and writes nothing.
    rig.publisher.served[DOC_URL] = (shell.serve / "version.json").read_bytes()
    rig.publisher.served[DOC_URL + ".sig"] = (shell.serve / "version.json.sig").read_bytes()
    before = _home_state(home)
    assert rig.error(old)["code"] == TrustCode.ROTATION_INVALID.value
    assert _home_state(home) == before

    # The replacement installer pins K3 and B2 and installs the K3 release.
    run = shell.install(public_pem(pins.k3), "--replace", main_pin=new_pin)
    assert run.returncode == 0, run.stderr
    assert layout.read_current_version(home) == "0.2.0"
    assert "decoy 0.2.0" in (home / "current" / "decoy").read_text()
    assert layout.version_dir("0.1.0", home).is_dir()
    state = trust_state.read_trust_state(home)
    assert state.epoch == 3
    assert state.main_key == public_pem(pins.k3)
    assert state.revoked == frozenset({fp(pins.k1), fp(pins.k2)})
    assert (home / "settings.json").read_bytes() == settings == SETTINGS
