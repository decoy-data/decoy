"""AT-XR-1 of the S0a3 plan: the committed pins and rotation statement decide a release set.

The three committed files are patched through the `release_pins` fixture. Every key is a
throwaway.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import candidate as cand
from packaging_tools import sign_release
from tests.conftest import public_pem
from tests.unit.distribution._helpers import needs_ssh_keygen
from tests.unit.release._set_fixture import SetFixture, make_set, rotate

from decoy.distribution import key_rotation, release_key

pytestmark = needs_ssh_keygen
X86 = "decoy-1.0.0-linux-x86_64.tar.gz"
PRIVATE_BLOCK = "-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2VwBCIEIA==\n-----END PRIVATE KEY-----\n"


@pytest.fixture
def fx(tmp_path, release_pins) -> SetFixture:
    return make_set(tmp_path, release_pins)


@pytest.fixture
def rotated(tmp_path, release_pins, monkeypatch) -> SetFixture:
    """A set after a committed rotation: K2 is the main pin and signs, B is still the backup."""
    rotate(release_pins, tmp_path, release_pins.k2, monkeypatch)
    return make_set(tmp_path, release_pins, key=release_pins.k2)


def verify(fx: SetFixture) -> frozenset[str]:
    return cand.verify_release_set(fx.dist, expected=fx.expected, artifact_base=fx.base)


def refuses(fx: SetFixture, code: str) -> None:
    with pytest.raises(ValueError) as caught:
        verify(fx)
    assert str(caught.value) == code


def doc_cell(fx: SetFixture, **edits: object) -> None:
    doc = fx.document()
    doc.update(edits)
    doc = {k: v for k, v in doc.items() if v is not None}
    fx.write_document(doc)
    fx.sidecars("version.json")
    fx.refresh("candidate")


def rebuild(fx: SetFixture, **pins: object) -> None:
    fx.make_bundle("linux-x86_64", **pins)  # type: ignore[arg-type]
    fx.refresh("primaries")


def test_the_matching_set_passes_without_a_statement(fx):
    assert len(verify(fx)) == 28


def test_the_matching_set_passes_with_a_statement(rotated):
    assert len(verify(rotated)) == 28


# ------------------------------------------------------------------------------ the statement
def test_a_committed_statement_must_be_in_version_json(rotated):
    doc_cell(rotated, key_rotation=None)
    refuses(rotated, "candidate_document_invalid")


def test_another_statement_in_version_json(rotated):
    doc_cell(rotated, key_rotation="b3RoZXI=")
    refuses(rotated, "candidate_document_invalid")


def test_a_document_that_carries_a_statement_when_none_is_committed(fx):
    doc_cell(fx, key_rotation="b3RoZXI=")
    refuses(fx, "candidate_document_invalid")


def test_a_bundle_holding_a_statement_when_none_is_committed(fx):
    rebuild(fx, statement=b'{"x":1}')
    refuses(fx, "candidate_rotation_mismatch")


def test_a_bundle_without_the_committed_statement(rotated):
    rebuild(rotated, statement=None)
    refuses(rotated, "candidate_rotation_mismatch")


# --------------------------------------------------------------------------------- backup pin
@pytest.mark.parametrize("committed", ["none", "statement"])
def test_a_bundle_with_a_backup_pin_that_is_not_the_committed_one(committed, request):
    cell = request.getfixturevalue("fx" if committed == "none" else "rotated")
    rebuild(cell, backup_pin=public_pem(Ed25519PrivateKey.generate()).encode())
    refuses(cell, "candidate_rotation_mismatch")


def test_a_bundle_with_no_backup_pin(fx):
    rebuild(fx, backup_pin=None)
    refuses(fx, "candidate_rotation_mismatch")


# ----------------------------------------------------------------------------------- main pin
@pytest.mark.parametrize("cell", ["placeholder", "key-b", "private-block", "comment"])
def test_a_bundle_whose_main_pin_is_not_the_committed_canonical_pin(fx, cell):
    own = fx.pins.main_file.read_text()
    pins = {
        "placeholder": release_key.PLACEHOLDER_MARKER + "\n",
        "key-b": public_pem(Ed25519PrivateKey.generate()),
        "private-block": own + PRIVATE_BLOCK,
        "comment": own + "# a comment\n",
    }
    rebuild(fx, main_pin=pins[cell].encode())
    refuses(fx, "candidate_bundle_key")


# ----------------------------------------------------------------------------- committed_pins
def no_key_loaded(monkeypatch) -> list[int]:
    calls: list[int] = []
    monkeypatch.setattr(sign_release, "load_private_key", lambda: calls.append(1))
    return calls


def test_committed_pins_returns_the_canonical_pins(release_pins, monkeypatch):
    calls = no_key_loaded(monkeypatch)
    pins = cand.committed_pins()
    assert pins.main_pem == public_pem(release_pins.k1)
    assert pins.backup_pem == public_pem(release_pins.b)
    assert pins.statement is None
    assert calls == []


@pytest.mark.parametrize(
    "cell", ["main-trailing", "backup-private", "backup-is-main", "backup-placeholder"]
)
def test_committed_pins_refuses_a_pin_that_is_not_canonical(release_pins, monkeypatch, cell):
    calls = no_key_loaded(monkeypatch)
    if cell == "main-trailing":
        release_pins.main_file.write_text(public_pem(release_pins.k1) + "trailing\n")
    elif cell == "backup-private":
        release_pins.backup_file.write_text(public_pem(release_pins.b) + PRIVATE_BLOCK)
    elif cell == "backup-is-main":
        release_pins.backup_file.write_text(public_pem(release_pins.k1))
    else:
        release_pins.backup_file.write_text(release_key.BACKUP_PLACEHOLDER_MARKER + "\n")
    with pytest.raises(ValueError, match=r"^candidate_rotation_mismatch$"):
        cand.committed_pins()
    assert calls == []


def test_committed_pins_refuses_a_statement_that_names_another_main_key(
    tmp_path, release_pins, monkeypatch
):
    rotate(release_pins, tmp_path, release_pins.k2, monkeypatch)
    calls = no_key_loaded(monkeypatch)
    release_pins.main_file.write_text(public_pem(release_pins.k3))
    with pytest.raises(ValueError, match=r"^candidate_rotation_mismatch$"):
        cand.committed_pins()
    assert key_rotation.committed_statement_bytes() is not None
    assert calls == []


def test_committed_pins_refuses_a_placeholder_main_pin(release_pins, monkeypatch):
    calls = no_key_loaded(monkeypatch)
    release_pins.main_file.write_text(release_key.PLACEHOLDER_MARKER + "\n")
    with pytest.raises(ValueError, match=r"^preflight_placeholder_key$"):
        cand.committed_pins()
    assert calls == []


def test_the_verifier_stops_at_a_bad_pin_before_reading_the_record(fx, monkeypatch):
    fx.pins.main_file.write_text(public_pem(fx.pins.k1) + "trailing\n")
    monkeypatch.setattr(cand, "read_candidate", lambda p: pytest.fail("record read"))
    refuses(fx, "candidate_rotation_mismatch")


# -------------------------------------------------------------------------- check_pin_files
def test_check_pin_files_refuses_two_copies_of_a_pin(fx, tmp_path):
    root = tmp_path / "root"
    for place in ("a", "b"):
        pin_dir = root / place / "python/lib/python3.12/site-packages/decoy/distribution"
        pin_dir.mkdir(parents=True)
        (pin_dir / "release_key.pub.pem").write_text(public_pem(fx.pins.k1))
        (pin_dir / "release_backup_key.pub.pem").write_text(public_pem(fx.pins.b))
    with pytest.raises(ValueError, match=r"^candidate_bundle_key$"):
        cand.check_pin_files(root, cand.committed_pins())


# ---------------------------------------------------------------- the trust anchors' own checkout
def test_pins_from_a_decoy_package_of_another_checkout_are_refused(fx, tmp_path, monkeypatch):
    other = tmp_path / "other-worktree" / "src" / "decoy" / "distribution"
    other.mkdir(parents=True)
    for module in (release_key, key_rotation):
        monkeypatch.setattr(module, "__file__", str(other / "x.py"))
    with pytest.raises(ValueError, match=r"^candidate_rotation_mismatch$"):
        cand.committed_pins()
    refuses(fx, "candidate_rotation_mismatch")


# ---------------------------------------------------------------------- bytes, not translated text
def test_a_crlf_checkout_pin_is_not_the_lf_bundle_pin(fx):
    fx.pins.main_file.write_bytes(public_pem(fx.pins.k1).replace("\n", "\r\n").encode())
    refuses(fx, "candidate_rotation_mismatch")


def test_a_crlf_backup_pin_is_refused(release_pins):
    release_pins.backup_file.write_bytes(public_pem(release_pins.b).replace("\n", "\r\n").encode())
    with pytest.raises(ValueError, match=r"^candidate_rotation_mismatch$"):
        cand.committed_pins()
