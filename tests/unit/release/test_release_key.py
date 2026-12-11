"""AT-P2: `release_key()` is the one place the release key is loaded, and it checks the pin first."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import sign_release
from packaging_tools.verified_install import StepFailed
from tests.conftest import ReleasePins, public_pem
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._stage_fixture import ROOT

from decoy.distribution import key_rotation, release_identity, release_key

rel_key = load_rel("_rel_key")
RELEASE_DIR = ROOT / "scripts" / "release"


def _private_pem(key: Ed25519PrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


class Calls:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.loader = 0
        self.pin = 0
        real_load, real_pin = sign_release.load_private_key, release_key.committed_main_pem

        def load() -> Ed25519PrivateKey:
            self.loader += 1
            return real_load()

        def pinned() -> str:
            self.pin += 1
            return real_pin()

        monkeypatch.setattr(sign_release, "load_private_key", load)
        monkeypatch.setattr(release_key, "committed_main_pem", pinned)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    for name in ("DECOY_RELEASE_KEY_PEM", "DECOY_RELEASE_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)
    return Calls(monkeypatch)


def _refused(code: str) -> None:
    with pytest.raises(StepFailed) as raised:
        rel_key.release_key()
    assert raised.value.code == code
    assert str(raised.value) == code


def test_release_key_checks(
    release_pins: ReleasePins, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Key A on both sides: the key comes back after one pin read and one load.
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(release_pins.k1))
    key = rel_key.release_key()
    assert public_pem(key) == public_pem(release_pins.k1)
    assert (calls.pin, calls.loader) == (1, 1)

    # Pinned key A, environment holds key B.
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(release_pins.k2))
    _refused("sign_key_mismatch")

    # No key in the environment, then a loader error (not an Ed25519 key).
    monkeypatch.delenv("DECOY_RELEASE_KEY_PEM")
    _refused("sign_key_mismatch")
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", "not a pem")
    _refused("sign_key_mismatch")

    # A refused release identity stops before the loader.
    before = calls.loader
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(release_pins.k1))
    monkeypatch.setattr(release_identity, "ARTIFACT_HOST_EXCEPTION", None)
    _refused("release_identity_mismatch")
    assert calls.loader == before


def test_a_placeholder_pin_refuses_before_the_key_is_read(
    calls: Calls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    placeholder = tmp_path / "release_key.pub.pem"
    placeholder.write_text(
        "-----BEGIN PUBLIC KEY-----\n__DECOY_RELEASE_PUBLIC_KEY__\n-----END PUBLIC KEY-----\n"
    )
    monkeypatch.setattr(release_key, "_KEY_FILE", placeholder)
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE", raising=False)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(Ed25519PrivateKey.generate()))
    _refused("preflight_placeholder_key")
    assert calls.loader == 0


def test_a_refusal_carries_no_key_text(
    release_pins: ReleasePins, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _private_pem(release_pins.k2)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", secret)
    with pytest.raises(StepFailed) as raised:
        rel_key.release_key()
    assert raised.value.__cause__ is None and raised.value.__context__ is None
    assert secret.splitlines()[1] not in repr(raised.value.args)


# ---- the one-caller walks


def _names(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.alias):
            found.add(node.name)
    return found


def loader_owners(directory: Path) -> set[str]:
    """Modules under `directory` that reference `load_private_key` in any form."""
    return {
        path.name
        for path in sorted(directory.glob("*.py"))
        if "load_private_key" in _names(ast.parse(path.read_text(encoding="utf-8")))
    }


def test_load_private_key_has_one_caller_under_scripts_release() -> None:
    assert loader_owners(RELEASE_DIR) == {"_rel_key.py"}


def test_release_key_has_no_second_read_of_the_pin_file() -> None:
    source = (RELEASE_DIR / "_rel_key.py").read_text(encoding="utf-8")
    assert "_KEY_FILE" not in _names(ast.parse(source))
    assert "committed_main_pem" in _names(ast.parse(source))


def test_the_walk_sees_a_seeded_bypass(tmp_path: Path) -> None:
    (tmp_path / "plain.py").write_text(
        "from x import sign_release\nsign_release.load_private_key()\n"
    )
    (tmp_path / "alias.py").write_text("from x import load_private_key as k\nk()\n")
    (tmp_path / "clean.py").write_text("import os\n")
    assert loader_owners(tmp_path) == {"plain.py", "alias.py"}


@pytest.mark.parametrize("kind", ["missing", "non_utf8", "malformed"])
def test_a_bad_pin_refuses_before_the_key_is_read(
    calls: Calls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str
) -> None:
    pin_file = tmp_path / "release_key.pub.pem"
    if kind == "non_utf8":
        pin_file.write_bytes(b"\xff\xfe\x00")
    elif kind == "malformed":
        pin_file.write_text("-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n")
    monkeypatch.setattr(release_key, "_KEY_FILE", pin_file)
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE", raising=False)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(Ed25519PrivateKey.generate()))
    _refused("sign_key_mismatch")
    assert calls.loader == 0


def test_a_decoy_package_of_another_checkout_is_refused(
    release_pins: ReleasePins, calls: Calls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = tmp_path / "other-worktree" / "src" / "decoy" / "distribution"
    other.mkdir(parents=True)
    monkeypatch.setattr(release_key, "__file__", str(other / "x.py"))
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(release_pins.k1))
    _refused("candidate_rotation_mismatch")
    assert (calls.pin, calls.loader) == (0, 0)


def test_another_worktree_first_on_the_import_path_is_refused(
    release_pins: ReleasePins, calls: Calls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Worktree B wins the import of both `candidate` and `decoy`, so every module agrees with
    itself; only the script's own root can tell."""
    from packaging_tools import candidate

    other = tmp_path / "worktree-b"
    for sub in ("src/decoy/distribution", "packaging_tools"):
        (other / sub).mkdir(parents=True)
    monkeypatch.setattr(candidate, "__file__", str(other / "packaging_tools" / "candidate.py"))
    monkeypatch.setattr(candidate, "_CHECKOUT_PACKAGE", other / "src" / "decoy")
    for module in (release_key, key_rotation):
        monkeypatch.setattr(module, "__file__", str(other / "src/decoy/distribution/x.py"))
    assert candidate.own_package()  # the old check is satisfied by B alone
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", _private_pem(release_pins.k1))
    _refused("candidate_rotation_mismatch")
    assert (calls.pin, calls.loader) == (0, 0)
