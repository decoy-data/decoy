"""UK2b of the UPGRADE-KEY plan: the release check at the `check-keys` command (AT-UK2-3, 4, 6, 10).
Every key is a throwaway under ``tmp_path``. No test reads or prints private key text."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import make_version_document, sign_release
from packaging_tools.verified_install import VerifiedInstall
from tests.conftest import ReleasePins, public_pem
from tests.unit.distribution._helpers import INSTALL_SH, REPO_ROOT, write_key

from decoy.distribution import key_rotation, release_key, signing
from decoy.distribution.release_identity import SITE_ORIGIN

PASSPHRASE = "throwaway-pass"
OK = "release keys ok"
OTHER_PIN = "check-keys: the installer pins another key than release_key.pub.pem"
NAMES_ANOTHER = "check-keys: the committed rotation statement names another main key"
NOT_VALID = "check-keys: the committed rotation statement does not validate"
BACKUP_PLACEHOLDER = "check-keys: the backup key is still the placeholder"
BACKUP_NOT_ED25519 = "check-keys: the backup key is not an Ed25519 public key"
BACKUP_IS_MAIN = "check-keys: the backup key equals the main key"
BACKUP_REVOKED = "check-keys: the backup key is revoked by the committed statement"
SIGNERS_OTHER = "check-keys: release_key.allowed_signers does not match release_key.pub.pem"
INSTALL_GUIDE = REPO_ROOT / "docs" / "install.md"


def _installer(tmp_path: Path, key: Ed25519PrivateKey, name: str = "install.sh") -> Path:
    out = tmp_path / name
    key_file = write_key(tmp_path / f"{name}.key", key)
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


def _write_signers(pins: ReleasePins) -> None:
    """The committed signer file for the current main pin, made by the real generator."""
    assert sign_release.main(["write-allowed-signers"]) == 0
    assert pins.main_file.with_name("release_key.allowed_signers").is_file()


def _pin_main(pins: ReleasePins, key: Ed25519PrivateKey) -> None:
    pins.main_file.write_text(public_pem(key), encoding="utf-8")
    _write_signers(pins)


@pytest.fixture(autouse=True)
def _matching_signers(release_pins: ReleasePins) -> None:
    """The fixture tree holds the signer file that matches its main pin (K1), as a checkout does."""
    _write_signers(release_pins)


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
    _write_signers(release_pins)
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
    from packaging_tools.verified_install import StepFailed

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
    argv += ["--base-url", f"{SITE_ORIGIN}/cli", "--out", str(out)]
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


# ------------------------------------------------------------------------------------ RW-N pair
def _signers(pins: ReleasePins) -> Path:
    return pins.main_file.with_name("release_key.allowed_signers")


def _signers_for(tmp_path: Path, pins: ReleasePins, key: Ed25519PrivateKey) -> bytes:
    """The generator's output for ``key``, kept as bytes while the fixture tree goes back."""
    keep = pins.main_file.read_text(encoding="utf-8")
    _pin_main(pins, key)
    out = _signers(pins).read_bytes()
    pins.main_file.write_text(keep, encoding="utf-8")
    _write_signers(pins)
    return out


def _fails_on_pair(tmp_path, pins, capsys, installer: Path) -> None:
    code, out, err = _check(installer, capsys)
    assert (code, out) == (1, "")
    assert err.strip() == SIGNERS_OTHER
    _no_key_text(out, err)


def test_a_real_pem_with_a_placeholder_signer_file_fails(tmp_path, release_pins, capsys):
    _signers(release_pins).write_text("__DECOY_RELEASE_SSH_PUBLIC_KEY__\n", encoding="utf-8")
    _fails_on_pair(tmp_path, release_pins, capsys, _installer(tmp_path, release_pins.k1))


def test_a_placeholder_pem_with_a_real_signer_file_fails_before_the_placeholder_exit(
    tmp_path, release_pins, capsys
):
    # Moving the comparison below the placeholder early return makes this case pass: it must not.
    marker = release_key.PLACEHOLDER_MARKER
    release_pins.main_file.write_text(
        f"-----BEGIN PUBLIC KEY-----\n{marker}\n-----END PUBLIC KEY-----\n", encoding="utf-8"
    )
    _pin_backup(release_pins, "not a key\n")
    assert _signers(release_pins).read_bytes() != b"__DECOY_RELEASE_SSH_PUBLIC_KEY__\n"
    _fails_on_pair(
        tmp_path, release_pins, capsys, _installer(tmp_path, Ed25519PrivateKey.generate())
    )


def test_a_signer_file_for_a_different_real_key_fails(tmp_path, release_pins, capsys):
    other = _signers_for(tmp_path, release_pins, release_pins.k2)
    _signers(release_pins).write_bytes(other)
    _fails_on_pair(tmp_path, release_pins, capsys, _installer(tmp_path, release_pins.k1))


def test_an_extra_signer_line_fails(tmp_path, release_pins, capsys):
    other = _signers_for(tmp_path, release_pins, release_pins.k2)
    _signers(release_pins).write_bytes(_signers(release_pins).read_bytes() + other)
    _fails_on_pair(tmp_path, release_pins, capsys, _installer(tmp_path, release_pins.k1))


def test_a_missing_signer_file_fails(tmp_path, release_pins, capsys):
    _signers(release_pins).unlink()
    _fails_on_pair(tmp_path, release_pins, capsys, _installer(tmp_path, release_pins.k1))


def test_a_malformed_main_pem_fails_closed(tmp_path, release_pins, capsys):
    installer = _installer(tmp_path, release_pins.k1)
    release_pins.main_file.write_text("not a key\n", encoding="utf-8")
    _fails_on_pair(tmp_path, release_pins, capsys, installer)


def test_matching_real_and_matching_placeholder_pairs_pass(tmp_path, release_pins, capsys):
    code, out, err = _check(_installer(tmp_path, release_pins.k1), capsys)
    assert (code, out.strip(), err) == (0, OK, "")


def test_rendering_a_throwaway_installer_leaves_the_signer_file_alone(tmp_path, release_pins):
    before = _signers(release_pins).read_bytes()
    _installer(tmp_path, Ed25519PrivateKey.generate())
    assert _signers(release_pins).read_bytes() == before


def test_write_allowed_signers_makes_the_one_formatter_line(release_pins):
    _signers(release_pins).unlink()
    assert sign_release.main(["write-allowed-signers"]) == 0
    expected = sign_release.allowed_signers_line(public_pem(release_pins.k1))
    assert _signers(release_pins).read_bytes() == expected.encode("utf-8")
    assert expected.endswith("\n") and expected.count("\n") == 1


def test_write_allowed_signers_writes_the_marker_for_the_exact_placeholder_pem(release_pins):
    marker = release_key.PLACEHOLDER_MARKER
    release_pins.main_file.write_text(
        f"-----BEGIN PUBLIC KEY-----\n{marker}\n-----END PUBLIC KEY-----\n", encoding="utf-8"
    )
    assert sign_release.main(["write-allowed-signers"]) == 0
    assert _signers(release_pins).read_bytes() == b"__DECOY_RELEASE_SSH_PUBLIC_KEY__\n"


def test_write_allowed_signers_fails_before_replacing_the_file(release_pins, capsys):
    before = _signers(release_pins).read_bytes()
    for bad in ("not a key\n", "", "-----BEGIN PUBLIC KEY-----\n__DECOY_RELEASE_PUBLIC_KEY__\n"):
        release_pins.main_file.write_text(bad, encoding="utf-8")
        assert sign_release.main(["write-allowed-signers"]) == 1
        assert _signers(release_pins).read_bytes() == before
    assert capsys.readouterr().err.strip().splitlines()[-1] == "write-allowed-signers: failed"


_TRAILING_BLOCK = "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"


def test_a_key_file_with_a_second_block_is_refused_by_the_generator_and_check_keys(
    tmp_path, release_pins, capsys
):
    """The signer line is derived only from a PEM that fills the whole file."""
    before = _signers(release_pins).read_bytes()
    installer = _installer(tmp_path, release_pins.k1)
    release_pins.main_file.write_text(
        public_pem(release_pins.k1) + _TRAILING_BLOCK, encoding="utf-8"
    )
    assert sign_release.main(["write-allowed-signers"]) == 1
    assert _signers(release_pins).read_bytes() == before
    _fails_on_pair(tmp_path, release_pins, capsys, installer)


def test_a_crlf_placeholder_pem_is_not_the_placeholder(tmp_path, release_pins, capsys):
    """The placeholder is compared as bytes, as the CI sentry does: CRLF is a malformed key."""
    marker = release_key.PLACEHOLDER_MARKER
    installer = _installer(tmp_path, Ed25519PrivateKey.generate())
    release_pins.main_file.write_bytes(
        f"-----BEGIN PUBLIC KEY-----\r\n{marker}\r\n-----END PUBLIC KEY-----\r\n".encode()
    )
    _signers(release_pins).write_bytes(b"__DECOY_RELEASE_SSH_PUBLIC_KEY__\n")
    _fails_on_pair(tmp_path, release_pins, capsys, installer)
    assert sign_release.main(["write-allowed-signers"]) == 1


def test_the_pair_tools_refuse_a_decoy_imported_from_another_checkout(
    tmp_path, release_pins, monkeypatch, capsys
):
    """An editable install that points at another tree must not make either command read or
    write that tree. The module path stands in for the other checkout."""
    installer = _installer(tmp_path, release_pins.k1)
    before = _signers(release_pins).read_bytes()
    _signers(release_pins).unlink()
    monkeypatch.setattr(release_key, "__file__", str(tmp_path / "other" / "release_key.py"))
    assert sign_release.main(["write-allowed-signers"]) == 1
    assert not _signers(release_pins).exists()
    _signers(release_pins).write_bytes(before)
    _fails_on_pair(tmp_path, release_pins, capsys, installer)


def _copy_checkout(dest: Path) -> Path:
    """The subtrees the signer imports, as a second checkout. Its signer file is absent."""
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(REPO_ROOT / "src" / "decoy", dest / "src" / "decoy", ignore=ignore)
    shutil.copytree(REPO_ROOT / "packaging_tools", dest / "packaging_tools", ignore=ignore)
    (dest / "src" / "decoy" / "distribution" / "release_key.allowed_signers").unlink(
        missing_ok=True
    )
    return dest


def test_the_script_of_one_checkout_refuses_the_packages_of_another_on_the_path(tmp_path):
    """Checkout A's script by file path, with B first on PYTHONPATH: `decoy` and `packaging_tools`
    both come from B, so every import agrees with itself. Only the script's own location can tell.
    B's signer file must stay absent and the failure line must be fixed text."""
    other = _copy_checkout(tmp_path / "checkout-b")
    signers = other / "src" / "decoy" / "distribution" / "release_key.allowed_signers"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(other / "src"), str(other)]))
    for name in ("DECOY_RELEASE_KEY_PEM", "DECOY_RELEASE_KEY_FILE"):
        env.pop(name, None)
    script = REPO_ROOT / "packaging_tools" / "sign_release.py"
    done = subprocess.run(
        [sys.executable, str(script), "write-allowed-signers"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert not signers.exists()
    assert str(other) not in done.stdout + done.stderr


def test_the_verifier_and_the_generator_share_one_formatter(tmp_path, release_pins, monkeypatch):
    """`sshsig_verify` builds its signer line with `allowed_signers_line`: a formatter that names
    another key makes a good signature fail."""
    _need_ssh_keygen()
    body = tmp_path / "doc"
    body.write_bytes(b"x")
    sig = tmp_path / "doc.sshsig"
    sign_release.sshsig_file(body, sig, release_pins.k1)
    assert sign_release.sshsig_verify(body, sig, public_pem(release_pins.k1))
    other = sign_release.allowed_signers_line(public_pem(release_pins.k2))
    monkeypatch.setattr(sign_release, "allowed_signers_line", lambda _pem: other)
    assert not sign_release.sshsig_verify(body, sig, public_pem(release_pins.k1))


# ----------------------------------------------------------------------------------------- AT-N2
def _need_ssh_keygen() -> None:
    """A missing tool fails the test; it never skips it."""
    assert shutil.which("ssh-keygen"), "AT-N2 needs ssh-keygen (OpenSSH 8.1 or newer) on this node"


def _guide_check_command() -> str:
    text = INSTALL_GUIDE.read_text(encoding="utf-8")
    section = re.search(
        r"^## Check the installer before you run it\n(.*?)(?=^## )", text, re.M | re.S
    )
    assert section, "the install guide has no 'Check the installer before you run it' section"
    (command,) = [
        ln for ln in section.group(1).splitlines() if ln.startswith("ssh-keygen -Y verify ")
    ]
    return command


def _run_guide_check(work: Path) -> int:
    return subprocess.run(
        ["sh", "-c", _guide_check_command()], cwd=work, capture_output=True, check=False
    ).returncode


def _checked_fixture(tmp_path: Path, pins: ReleasePins) -> Path:
    """A directory with the installer rendered for K1, its SSHSIG and the generator's signer file."""
    work = tmp_path / "check"
    work.mkdir()
    text = sign_release.render_installer(
        INSTALL_SH.read_text(encoding="utf-8"), public_pem(pins.k1)
    )
    (work / "install.sh").write_text(text, encoding="utf-8")
    sign_release.sshsig_file(work / "install.sh", work / "install.sh.sshsig", pins.k1)
    shutil.copy(_signers(pins), work / "release_key.allowed_signers")
    return work


def test_at_n2_the_guide_check_passes_for_the_good_installer_and_fails_otherwise(
    tmp_path, release_pins
):
    _need_ssh_keygen()
    work = _checked_fixture(tmp_path, release_pins)
    assert _run_guide_check(work) == 0
    good = (work / "install.sh").read_bytes()
    (work / "install.sh").write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    assert _run_guide_check(work) != 0
    (work / "install.sh").write_bytes(good)
    assert _run_guide_check(work) == 0
    (work / "release_key.allowed_signers").write_bytes(
        _signers_for(tmp_path, release_pins, release_pins.k2)
    )
    assert _run_guide_check(work) != 0


def test_at_n2_the_guide_downloads_the_file_the_repository_commits():
    text = INSTALL_GUIDE.read_text(encoding="utf-8")
    url = re.search(r"https://raw\.githubusercontent\.com/decoy-data/decoy/main/(\S+)", text)
    assert url, "the guide gives no raw GitHub address for the signer file"
    assert (REPO_ROOT / url.group(1)).is_file()
