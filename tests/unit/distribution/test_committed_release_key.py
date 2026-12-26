"""The main release public key that the repository commits is the real one.

These tests read the committed files on purpose. Every other test pins its own pair through
`tests/release_pins.py` or the `release_pins` fixture.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from packaging_tools import sign_release

from decoy.distribution import key_rotation, release_key

# SHA-256 of the DER form (SubjectPublicKeyInfo) of the first main key. The engine repository pins the
# same value for `.github/release-keys/decoy-release-key.pub.pem`.
FIRST_MAIN_KEY = "26c86dcc52f508e49bc98abed32e1887ecc439b28d2c5ec85b47bc3ea06f3058"


def _der_sha256(pem: str) -> str:
    key = serialization.load_pem_public_key(pem.encode("ascii"))
    der = key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return hashlib.sha256(der).hexdigest()


def test_the_committed_main_key_is_the_release_key():
    """Until a rotation, the main key is the first one. After it, the committed statement names the
    main key, and the backup key signed that statement."""
    main, statement = release_key.committed_main_pem(), key_rotation.committed_statement_bytes()
    if statement is None:
        assert _der_sha256(main) == FIRST_MAIN_KEY
    assert (
        key_rotation.check_release_pins(main, release_key.committed_backup_pem(), statement) == []
    )


def test_check_keys_accepts_the_committed_pins_and_a_rendered_installer(tmp_path: Path, capsys):
    """The installer template is filled from the committed key at publish time. The template itself
    keeps its placeholders, and `check-keys` refuses it."""
    template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
    installer = tmp_path / "install.sh"
    installer.write_text(
        sign_release.render_installer(template, release_key.committed_main_pem()), encoding="utf-8"
    )
    assert sign_release.main(["check-keys", str(installer)]) == 0
    assert capsys.readouterr().out == "release keys ok\n"
    assert sign_release.main(["check-keys", str(sign_release.INSTALLER_TEMPLATE)]) == 1
