"""UK2b of the UPGRADE-KEY plan: the release check at the `check-keys` command (AT-UK2-3, 4, 6, 10).
Every key is a throwaway under ``tmp_path``. No test reads or prints private key text."""

from __future__ import annotations

import getpass
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import make_version_document, sign_release
from packaging_tools._verified_install import VerifiedInstall
from tests.conftest import ReleasePins, public_pem
from tests.unit.distribution._helpers import INSTALL_SH

from decoy.distribution import key_rotation, release_key, signing

PASSPHRASE = "throwaway-pass"
OK = "release keys ok"
OTHER_PIN = "check-keys: the installer pins another key than release_key.pub.pem"
NAMES_ANOTHER = "check-keys: the committed rotation statement names another main key"
NOT_VALID = "check-keys: the committed rotation statement does not validate"
BACKUP_PLACEHOLDER = "check-keys: the backup key is still the placeholder"
BACKUP_NOT_ED25519 = "check-keys: the backup key is not an Ed25519 public key"
BACKUP_IS_MAIN = "check-keys: the backup key equals the main key"
BACKUP_REVOKED = "check-keys: the backup key is revoked by the committed statement"


def _private(path: Path, key: Ed25519PrivateKey) -> Path:
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return path


def _installer(tmp_path: Path, key: Ed25519PrivateKey, name: str = "install.sh") -> Path:
    out = tmp_path / name
    key_file = _private(tmp_path / f"{name}.key", key)
    argv = ["inject-keys", "--key", str(key_file), "--in", str(INSTALL_SH), "--out", str(out)]
    assert sign_release.main(argv) == 0
    return out


def _check(installer: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    code = sign_release.main(["check-keys", str(installer)])
    seen = capsys.readouterr()
    return code, seen.out, seen.err


def _no_key_text(*streams: str) -> None:
    for text in streams:
        assert "-----" not in text and PASSPHRASE not in text


@pytest.fixture(autouse=True)
def _answers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": PASSPHRASE)
    for name in ("DECOY_RELEASE_KEY_PEM", "DECOY_RELEASE_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)


def _rotate(pins: ReleasePins, tmp_path: Path, new: Ed25519PrivateKey, epoch: int) -> None:
    """Sign a real statement with the backup key: the current main pin is revoked, `new` is next."""
    backup = tmp_path / f"B{epoch}.enc"
    backup.write_bytes(
        pins.b.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(PASSPHRASE.encode()),
        )
    )
    new_pub = tmp_path / f"new{epoch}.pub"
    new_pub.write_text(public_pem(new), encoding="utf-8")
    argv = ["rotation", "--backup-key-file", str(backup), "--new-main-pub", str(new_pub)]
    argv += ["--epoch", str(epoch), "--revoke-pub", str(pins.main_file)]
    assert sign_release.main(argv) == 0


def _pin_main(pins: ReleasePins, key: Ed25519PrivateKey) -> None:
    pins.main_file.write_text(public_pem(key), encoding="utf-8")


def _pin_backup(pins: ReleasePins, text: str) -> None:
    pins.backup_file.write_text(text, encoding="utf-8")


# ------------------------------------------------------------------------------- AT-UK2-4
def test_a_consistent_set_prints_release_keys_ok(tmp_path, release_pins, capsys):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    _pin_main(release_pins, release_pins.k2)
    code, out, err = _check(_installer(tmp_path, release_pins.k2), capsys)
    assert (code, out.strip(), err) == (0, OK, "")


def test_a_pin_of_k2_and_a_statement_naming_k3_fails(tmp_path, release_pins, capsys):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    _pin_main(release_pins, release_pins.k2)
    _rotate(release_pins, tmp_path, release_pins.k3, 3)
    code, out, err = _check(_installer(tmp_path, release_pins.k2), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == NAMES_ANOTHER
    _no_key_text(out, err)


def test_a_statement_signed_by_another_key_fails(tmp_path, release_pins, capsys):
    payload = key_rotation.next_statement(
        None,
        public_pem(release_pins.k1),
        public_pem(release_pins.k2),
        2,
        [public_pem(release_pins.k1)],
        "2027-03-01T00:00:00Z",
    )
    assert isinstance(payload, dict)
    envelope = {
        "alg": signing.SIGNATURE_ALG,
        "payload": payload,
        "signature": sign_release.sign_bytes(signing.canonical_bytes(payload), release_pins.k3),
        "public_key": public_pem(release_pins.k3),
    }
    release_pins.statement_file.write_bytes(signing.canonical_bytes(envelope))
    _pin_main(release_pins, release_pins.k2)
    code, out, err = _check(_installer(tmp_path, release_pins.k2), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == NOT_VALID
    _no_key_text(out, err)


def test_a_half_commit_with_the_old_pin_and_a_statement_naming_k2_fails(
    tmp_path, release_pins, capsys
):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    code, out, err = _check(_installer(tmp_path, release_pins.k1), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == NAMES_ANOTHER


# ------------------------------------------------------------------------------- AT-UK2-6
def test_no_statement_and_a_real_backup_is_ok(tmp_path, release_pins, capsys):
    code, out, err = _check(_installer(tmp_path, release_pins.k1), capsys)
    assert (code, out.strip(), err) == (0, OK, "")


def _bad_backups(pins: ReleasePins) -> dict[str, tuple[str, str]]:
    marker = release_key.BACKUP_PLACEHOLDER_MARKER
    return {
        "placeholder": (
            f"-----BEGIN PUBLIC KEY-----\n{marker}\n-----END PUBLIC KEY-----\n",
            BACKUP_PLACEHOLDER,
        ),
        "not ed25519": ("not a key\n", BACKUP_NOT_ED25519),
        "equal to main": (public_pem(pins.k1), BACKUP_IS_MAIN),
    }


@pytest.mark.parametrize("which", ["placeholder", "not ed25519", "equal to main"])
def test_a_bad_backup_pin_fails_with_a_real_main_pin_and_no_flag(
    tmp_path, release_pins, capsys, which
):
    text, line = _bad_backups(release_pins)[which]
    _pin_backup(release_pins, text)
    code, out, err = _check(_installer(tmp_path, release_pins.k1), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == line
    _no_key_text(out, err)


def test_a_backup_listed_in_the_committed_revokes_fails(tmp_path, release_pins, capsys):
    # The statement revokes K1 and B together: it is signed by B, so B was never revoked by
    # the signer. A hand-built payload is the only way to get one, and it must still fail.
    payload = {
        "schema_version": key_rotation.STATEMENT_SCHEMA,
        "epoch": 2,
        "main_key": public_pem(release_pins.k2),
        "revokes": sorted(
            [
                signing.fingerprint(public_pem(release_pins.k1)),
                signing.fingerprint(public_pem(release_pins.b)),
            ]
        ),
        "issued": "2027-03-01T00:00:00Z",
    }
    envelope = {
        "alg": signing.SIGNATURE_ALG,
        "payload": payload,
        "signature": sign_release.sign_bytes(signing.canonical_bytes(payload), release_pins.b),
        "public_key": public_pem(release_pins.b),
    }
    release_pins.statement_file.write_bytes(signing.canonical_bytes(envelope))
    _pin_main(release_pins, release_pins.k2)
    code, out, err = _check(_installer(tmp_path, release_pins.k2), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == BACKUP_REVOKED


def test_a_placeholder_main_pin_with_a_throwaway_installer_is_ok_as_today(
    tmp_path, release_pins, capsys
):
    marker = release_key.PLACEHOLDER_MARKER
    release_pins.main_file.write_text(
        f"-----BEGIN PUBLIC KEY-----\n{marker}\n-----END PUBLIC KEY-----\n", encoding="utf-8"
    )
    _pin_backup(release_pins, "not a key\n")
    code, out, err = _check(_installer(tmp_path, Ed25519PrivateKey.generate()), capsys)
    assert (code, out.strip(), err) == (0, OK, "")


# ------------------------------------------------------------------------------ AT-UK2-10
def test_an_installer_pinning_k1_fails_when_the_package_pins_k2(tmp_path, release_pins, capsys):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    _pin_main(release_pins, release_pins.k2)
    code, out, err = _check(_installer(tmp_path, release_pins.k1), capsys)
    assert (code, out) == (1, "")
    assert err.strip() == OTHER_PIN
    _no_key_text(out, err)


def test_an_installer_pinning_k2_passes_when_the_package_pins_k2(tmp_path, release_pins, capsys):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    _pin_main(release_pins, release_pins.k2)
    code, out, _err = _check(_installer(tmp_path, release_pins.k2), capsys)
    assert (code, out.strip()) == (0, OK)


def test_the_smoke_installer_step_asks_installer_pin_matches(tmp_path, release_pins, monkeypatch):
    calls: list[str] = []
    real = sign_release.installer_pin_matches

    def spy(text: str, public: str) -> bool:
        calls.append(public)
        return real(text, public)

    monkeypatch.setattr(sign_release, "installer_pin_matches", spy)
    installer = _installer(tmp_path, release_pins.k2)
    step = VerifiedInstall.__new__(VerifiedInstall)
    step.listing = {"install.sh": "x"}
    step.copy = installer.parent
    step.pub_pem = public_pem(release_pins.k2)
    step.installer_key()
    assert calls == [public_pem(release_pins.k2)]
    step.pub_pem = public_pem(release_pins.k1)
    from packaging_tools._verified_install import StepFailed

    with pytest.raises(StepFailed):
        step.installer_key()


# -------------------------------------------------------------------------------- AT-UK2-3
def _built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    name = "decoy-1.0.0-linux-x86_64.tar.gz"
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / name).write_bytes(b"x")
    (dist / f"{name}.sig").write_text("c2ln\n")
    (dist / f"{name}.sha256").write_text(hashlib.sha256(b"x").hexdigest() + f"  {name}\n")
    out = tmp_path / "version.json"
    argv = ["--version", "1.0.0", "--min-supported", "1.0.0", "--dist", str(dist)]
    argv += ["--base-url", "https://decoy.dev/cli", "--out", str(out)]
    assert make_version_document.main(argv) == 0
    return json.loads(out.read_bytes())


def test_the_version_document_carries_the_committed_statement_string_equal(
    tmp_path, release_pins, monkeypatch
):
    _rotate(release_pins, tmp_path, release_pins.k2, 2)
    document = _built(tmp_path, monkeypatch)
    assert document["key_rotation"] == key_rotation.committed_statement()


def test_the_version_document_omits_the_field_when_none_is_committed(
    tmp_path, release_pins, monkeypatch
):
    assert "key_rotation" not in _built(tmp_path, monkeypatch)
