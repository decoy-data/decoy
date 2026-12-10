"""UK2a of the UPGRADE-KEY plan: the rotation signer (AT-UK2-1, 2, 7, 9, 11), the shared backup-key
loader, the successor rule and the ignore rules for private key files. Every key is a throwaway
generated under ``tmp_path``; no test prints or asserts on private key text."""

from __future__ import annotations

import getpass
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import sign_release
from tests.conftest import ReleasePins, public_pem

from decoy.distribution import key_rotation, signing

ROOT = Path(__file__).resolve().parents[3]
PASSPHRASE = "throwaway-pass"
ISSUED = "2027-03-01T00:00:00Z"
BAD_FILE = "rotation: failed; the key file does not match the committed backup key"
PLACEHOLDER = "rotation: the main key is still the placeholder"
NOT_ONE_ABOVE = "rotation: the epoch must be one above the committed statement"
NOT_NAMED = "rotation: the committed statement does not name the committed main key"
NO_OUTGOING = "rotation: the revoke list must include the current main key"
NOT_VALID = "rotation: the new statement does not validate"
NOT_SIGNED = "rotation: the committed statement is not signed by the pinned backup key"


def _fp(key: Ed25519PrivateKey) -> str:
    return signing.fingerprint(public_pem(key))


def _encrypted(path: Path, key: Ed25519PrivateKey) -> Path:
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(PASSPHRASE.encode()),
        )
    )
    return path


def _pub(path: Path, key: Ed25519PrivateKey) -> Path:
    path.write_text(public_pem(key), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _answers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": PASSPHRASE)
    for name in ("DECOY_RELEASE_KEY_PEM", "DECOY_RELEASE_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sign_release, "_now_utc", lambda: ISSUED, raising=False)


@pytest.fixture
def backup_file(tmp_path: Path, release_pins: ReleasePins) -> Path:
    return _encrypted(tmp_path / "B.enc", release_pins.b)


def _rotate(
    backup: Path, new: Path, epoch: int, *revoke: Path, extra: list[str] | None = None
) -> int:
    argv = ["rotation", "--backup-key-file", str(backup), "--new-main-pub", str(new)]
    argv += ["--epoch", str(epoch)]
    for r in revoke:
        argv += ["--revoke-pub", str(r)]
    return sign_release.main(argv + (extra or []))


def _written(pins: ReleasePins) -> dict:
    envelope = json.loads(pins.statement_file.read_bytes())
    assert signing.canonical_bytes(envelope) == pins.statement_file.read_bytes()
    return envelope


def _check_no_key_text(capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    seen = capsys.readouterr()
    assert "PRIVATE" not in seen.out + seen.err and PASSPHRASE not in seen.out + seen.err
    return seen.out, seen.err


# ------------------------------------------------------------------------------- AT-UK2-1
def test_first_rotation_writes_a_statement_the_validator_accepts(
    tmp_path, release_pins, backup_file, capsys
):
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, new, 2, release_pins.main_file) == 0
    envelope = _written(release_pins)
    statement = key_rotation.validate_statement(envelope, backup_pem=public_pem(release_pins.b))
    assert statement.epoch == 2
    assert statement.main_key == public_pem(release_pins.k2)
    assert statement.revokes == {_fp(release_pins.k1)}
    assert envelope["payload"]["issued"] == ISSUED
    out, err = _check_no_key_text(capsys)
    assert "-----" not in out + err


def test_the_statement_is_signed_with_the_file_key_not_the_ci_environment_key(
    tmp_path, release_pins, backup_file, monkeypatch
):
    # M20: loading through load_private_key() would sign with the CI secret instead.
    ci = Ed25519PrivateKey.generate()
    monkeypatch.setenv(
        "DECOY_RELEASE_KEY_PEM",
        ci.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
    )
    assert (
        _rotate(backup_file, _pub(tmp_path / "K2.pub", release_pins.k2), 2, release_pins.main_file)
        == 0
    )
    assert _written(release_pins)["public_key"] == public_pem(release_pins.b)


# ------------------------------------------------------------------------------- AT-UK2-2
def test_a_missing_backup_key_file_is_a_parser_error(tmp_path, release_pins, monkeypatch, capsys):
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", "x")
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    argv = ["rotation", "--new-main-pub", str(new), "--epoch", "2", "--revoke-pub"]
    with pytest.raises(SystemExit) as info:
        sign_release.main([*argv, str(release_pins.main_file)])
    assert info.value.code == 2
    assert "--backup-key-file" in capsys.readouterr().err
    assert not release_pins.statement_file.exists()


@pytest.mark.parametrize("which", ["backup", "old main"])
def test_a_new_main_key_equal_to_the_backup_or_the_outgoing_key_does_not_validate(
    tmp_path, release_pins, backup_file, capsys, which
):
    # M21: accepting a new main key equal to the backup.
    new = (
        release_pins.main_file if which == "old main" else _pub(tmp_path / "B.pub", release_pins.b)
    )
    assert _rotate(backup_file, new, 2, release_pins.main_file) == 1
    _out, err = _check_no_key_text(capsys)
    assert err.strip() == NOT_VALID
    assert not release_pins.statement_file.exists()


@pytest.mark.parametrize("epoch", [2, 4])
def test_the_epoch_must_be_one_above_the_committed_statement(
    tmp_path, release_pins, backup_file, capsys, epoch
):
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, k2, 2, release_pins.main_file) == 0
    before = release_pins.statement_file.read_bytes()
    release_pins.main_file.write_text(public_pem(release_pins.k2), encoding="utf-8")
    capsys.readouterr()
    k3 = _pub(tmp_path / "K3.pub", release_pins.k3)
    assert _rotate(backup_file, k3, epoch, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == NOT_ONE_ABOVE
    assert release_pins.statement_file.read_bytes() == before


def test_the_first_epoch_must_be_two(tmp_path, release_pins, backup_file, capsys):
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, k2, 3, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == NOT_ONE_ABOVE
    assert not release_pins.statement_file.exists()


def test_a_placeholder_main_pin_is_refused(tmp_path, release_pins, backup_file, capsys):
    from decoy.distribution import release_key

    release_pins.main_file.write_text(
        f"-----BEGIN PUBLIC KEY-----\n{release_key.PLACEHOLDER_MARKER}\n-----END PUBLIC KEY-----\n",
        encoding="utf-8",
    )
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, new, 2, new) == 1
    assert _check_no_key_text(capsys)[1].strip() == PLACEHOLDER
    assert not release_pins.statement_file.exists()


# ------------------------------------------------------------------------------- AT-UK2-7
@pytest.mark.parametrize("case", ["plain keygen", "other public half"])
def test_a_key_file_that_is_not_the_committed_backup_key_is_refused_and_backup_check_agrees(
    tmp_path, release_pins, capsys, case
):
    if case == "plain keygen":
        f = tmp_path / "plain.key"
        f.write_bytes(
            release_pins.b.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    else:
        f = _encrypted(tmp_path / "k3.enc", release_pins.k3)
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(f, new, 2, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == BAD_FILE
    assert not release_pins.statement_file.exists()
    assert sign_release.main(["backup-check", "--backup-key-file", str(f)]) == 1
    assert _check_no_key_text(capsys)[1].strip() == BAD_FILE.replace("rotation:", "backup-check:")


def test_rotation_and_backup_check_load_the_key_through_one_function():
    assert callable(sign_release._load_backup_key)
    import inspect

    for name in ("_cmd_rotation", "_cmd_backup_check"):
        assert "_load_backup_key" in inspect.getsource(getattr(sign_release, name))


# ------------------------------------------------------------------------------- AT-UK2-9
def test_the_first_rotation_must_revoke_the_outgoing_key(
    tmp_path, release_pins, backup_file, capsys
):
    # M55: dropping rule 4.
    k2, k3 = _pub(tmp_path / "K2.pub", release_pins.k2), _pub(tmp_path / "K3.pub", release_pins.k3)
    assert _rotate(backup_file, k2, 2, k3) == 1
    assert _check_no_key_text(capsys)[1].strip() == NO_OUTGOING
    assert not release_pins.statement_file.exists()


def test_a_later_rotation_must_revoke_the_outgoing_key_and_carries_earlier_revocations(
    tmp_path, release_pins, backup_file, capsys
):
    # M55 for a later rotation; M56 building `revokes` from the given keys only.
    k1 = release_pins.main_file.read_text(encoding="utf-8")
    k1_pub = tmp_path / "K1.pub"
    k1_pub.write_text(k1, encoding="utf-8")
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, k2, 2, k1_pub) == 0
    release_pins.main_file.write_text(public_pem(release_pins.k2), encoding="utf-8")
    before = release_pins.statement_file.read_bytes()
    k3 = _pub(tmp_path / "K3.pub", release_pins.k3)
    capsys.readouterr()
    assert _rotate(backup_file, k3, 3, k1_pub) == 1
    assert _check_no_key_text(capsys)[1].strip() == NO_OUTGOING
    assert release_pins.statement_file.read_bytes() == before
    assert _rotate(backup_file, k3, 3, release_pins.main_file) == 0
    statement = key_rotation.validate_statement(
        _written(release_pins), backup_pem=public_pem(release_pins.b)
    )
    assert statement.epoch == 3
    assert statement.revokes == {_fp(release_pins.k1), _fp(release_pins.k2)}


# ------------------------------------------------------------------------------ AT-UK2-11
def test_a_resumed_rotation_on_a_tree_that_already_moved_names_the_stale_pin(
    tmp_path, release_pins, backup_file, capsys
):
    # M58: dropping rule 2.
    k2, k3 = _pub(tmp_path / "K2.pub", release_pins.k2), _pub(tmp_path / "K3.pub", release_pins.k3)
    assert _rotate(backup_file, k2, 2, release_pins.main_file) == 0
    before = release_pins.statement_file.read_bytes()
    capsys.readouterr()
    assert _rotate(backup_file, k3, 2, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == NOT_NAMED
    assert release_pins.statement_file.read_bytes() == before
    release_pins.statement_file.unlink()
    assert _rotate(backup_file, k3, 2, release_pins.main_file) == 0


# ------------------------------------------------------- recovery release and the committed file
def test_a_committed_statement_the_pinned_backup_did_not_sign_is_refused_without_the_flag(
    tmp_path, release_pins, capsys, monkeypatch
):
    # Epoch 2 was signed by the old backup key; the pinned backup is now a new key (recovery).
    old = Ed25519PrivateKey.generate()
    release_pins.backup_file.write_text(public_pem(old), encoding="utf-8")
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(_encrypted(tmp_path / "B0.enc", old), k2, 2, release_pins.main_file) == 0
    release_pins.backup_file.write_text(public_pem(release_pins.b), encoding="utf-8")
    release_pins.main_file.write_text(public_pem(release_pins.k2), encoding="utf-8")
    new_backup = _encrypted(tmp_path / "B.enc", release_pins.b)
    k3 = _pub(tmp_path / "K3.pub", release_pins.k3)
    capsys.readouterr()
    assert _rotate(new_backup, k3, 3, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == NOT_SIGNED
    old_pub = _pub(tmp_path / "B0.pub", old)
    extra = ["--previous-backup-pub", str(old_pub)]
    assert _rotate(new_backup, k3, 3, release_pins.main_file, extra=extra) == 0
    envelope = _written(release_pins)
    statement = key_rotation.validate_statement(envelope, backup_pem=public_pem(release_pins.b))
    assert statement.epoch == 3
    assert statement.revokes == {_fp(release_pins.k1), _fp(release_pins.k2)}


# ------------------------------------------------------------------ Codex R1 regressions
def _private_pem(key: Ed25519PrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.mark.parametrize("role", ["new main", "revoke"])
def test_an_input_that_holds_a_private_key_block_never_reaches_the_statement(
    tmp_path, release_pins, backup_file, capsys, role
):
    mixed = tmp_path / "mixed.pub"
    mixed.write_text(public_pem(release_pins.k2) + _private_pem(release_pins.k2), encoding="utf-8")
    if role == "new main":
        code = _rotate(backup_file, mixed, 2, release_pins.main_file)
    else:
        code = _rotate(
            backup_file,
            _pub(tmp_path / "K2.pub", release_pins.k2),
            2,
            release_pins.main_file,
            mixed,
        )
    out, err = _check_no_key_text(capsys)
    assert code == 1 and "PRIVATE" not in out + err
    assert not release_pins.statement_file.exists()


def test_the_statement_holds_only_the_canonical_public_key(tmp_path, release_pins, backup_file):
    padded = tmp_path / "K2.pub"
    padded.write_text("junk before\n" + public_pem(release_pins.k2) + "junk after\n")
    assert _rotate(backup_file, padded, 2, release_pins.main_file) == 0
    assert _written(release_pins)["payload"]["main_key"] == public_pem(release_pins.k2)
    assert b"PRIVATE" not in release_pins.statement_file.read_bytes()


@pytest.mark.parametrize("bad", ["missing", "garbage", "private"])
def test_a_revoke_key_that_does_not_load_refuses_and_keeps_the_prior_bytes(
    tmp_path, release_pins, backup_file, capsys, bad
):
    k2, k3 = _pub(tmp_path / "K2.pub", release_pins.k2), _pub(tmp_path / "K3.pub", release_pins.k3)
    assert _rotate(backup_file, k2, 2, release_pins.main_file) == 0
    release_pins.main_file.write_text(public_pem(release_pins.k2), encoding="utf-8")
    prior = release_pins.statement_file.read_bytes()
    extra = tmp_path / "x.pub"
    if bad == "garbage":
        extra.write_text("not a key")
    if bad == "private":
        extra.write_text(_private_pem(release_pins.k3))
    capsys.readouterr()
    assert _rotate(backup_file, k3, 3, release_pins.main_file, extra) == 1
    assert _check_no_key_text(capsys)[1].strip() == "rotation: a revoke key could not be read"
    assert release_pins.statement_file.read_bytes() == prior


@pytest.mark.parametrize("role", ["new main", "revoke"])
def test_a_binary_der_private_key_is_refused_without_echoing_a_byte(
    tmp_path, release_pins, backup_file, capsys, role
):
    der = release_pins.k3.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    blob = tmp_path / "k.der"
    blob.write_bytes(der)
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    if role == "new main":
        code = _rotate(backup_file, blob, 2, release_pins.main_file)
    else:
        code = _rotate(backup_file, k2, 2, release_pins.main_file, blob)
    _out, err = _check_no_key_text(capsys)
    assert code == 1 and "Traceback" not in err
    assert err.strip() in {
        "rotation: the new statement does not validate",
        "rotation: a revoke key could not be read",
    }
    assert "byte" not in err and "codec" not in err
    assert not release_pins.statement_file.exists()


@pytest.mark.parametrize("role", ["new main", "revoke"])
def test_a_file_with_two_public_keys_is_refused(tmp_path, release_pins, backup_file, capsys, role):
    two = tmp_path / "two.pub"
    two.write_text(public_pem(release_pins.k2) + public_pem(release_pins.k3), encoding="utf-8")
    if role == "new main":
        code = _rotate(backup_file, two, 2, release_pins.main_file)
    else:
        k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
        code = _rotate(backup_file, k2, 2, release_pins.main_file, two)
    assert code == 1
    _check_no_key_text(capsys)
    assert not release_pins.statement_file.exists()


def test_the_dev_override_cannot_stand_in_for_a_placeholder_main_pin(
    tmp_path, release_pins, backup_file, capsys, monkeypatch
):
    from decoy.distribution import release_key

    dev = _pub(tmp_path / "dev.pub", Ed25519PrivateKey.generate())
    release_pins.main_file.write_text(
        f"-----BEGIN PUBLIC KEY-----\n{release_key.PLACEHOLDER_MARKER}\n-----END PUBLIC KEY-----\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DECOY_RELEASE_PUBKEY_FILE", str(dev))
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(backup_file, new, 2, dev) == 1
    assert _check_no_key_text(capsys)[1].strip() == PLACEHOLDER
    assert not release_pins.statement_file.exists()


def test_the_backup_override_cannot_replace_the_committed_backup_pin(
    tmp_path, release_pins, capsys, monkeypatch
):
    other = Ed25519PrivateKey.generate()
    monkeypatch.setenv("DECOY_RELEASE_BACKUP_PUBKEY_FILE", str(_pub(tmp_path / "o.pub", other)))
    new = _pub(tmp_path / "K2.pub", release_pins.k2)
    assert _rotate(_encrypted(tmp_path / "o.enc", other), new, 2, release_pins.main_file) == 1
    assert _check_no_key_text(capsys)[1].strip() == BAD_FILE
    assert not release_pins.statement_file.exists()


def test_a_statement_the_release_check_would_refuse_is_never_written(
    tmp_path, release_pins, backup_file, capsys
):
    # Revoking the backup key along with the outgoing key validates, but check_release_pins refuses it.
    k2 = _pub(tmp_path / "K2.pub", release_pins.k2)
    b_pub = _pub(tmp_path / "B.pub", release_pins.b)
    release_pins.statement_file.write_bytes(b"prior bytes")
    # The prior bytes are not a valid statement, so remove them for a first rotation attempt.
    release_pins.statement_file.unlink()
    assert _rotate(backup_file, k2, 2, release_pins.main_file, b_pub) == 1
    assert _check_no_key_text(capsys)[1].strip() == NOT_VALID
    assert not release_pins.statement_file.exists()


# --------------------------------------------------------------------- the successor rule alone
def test_next_statement_returns_problem_lines_in_rule_order():
    k1, k2 = public_pem(Ed25519PrivateKey.generate()), public_pem(Ed25519PrivateKey.generate())
    out = key_rotation.next_statement(None, k1, k2, 2, [k1], ISSUED)
    assert (
        isinstance(out, dict) and out["epoch"] == 2 and out["revokes"] == [signing.fingerprint(k1)]
    )
    assert key_rotation.next_statement(None, k1, k2, 3, [k2], ISSUED) == [NOT_ONE_ABOVE]
    assert key_rotation.next_statement(None, k1, k2, 2, [k2], ISSUED) == [NO_OUTGOING]


# ----------------------------------------------------------------------- .gitignore and docs
def test_the_root_gitignore_ignores_private_key_files():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.key" in lines and "*.enc" in lines


def test_the_keygen_docstring_says_the_main_key_is_made_on_the_release_workstation():
    doc = " ".join((sign_release._cmd_keygen.__doc__ or "").split())
    assert "release workstation" in doc and "secret store" not in doc
    assert "--encrypt" in doc
