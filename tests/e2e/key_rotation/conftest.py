"""Local harness of the key-rotation drills (UPGRADE-KEY UK2c).

It sits over `tests.conftest.ReleasePins` and the file-backed `Channel` of
`tests/unit/distribution/_channel.py` and edits neither. The signer side (the real `rotation`
command, the version documents) reads the release pins; each client is a runtime with its own
main and backup pin files and its own home, so a client can keep an old pin while the release
tree moves on. Nothing here calls `_channel.statement_field`: every statement is the file the
real `rotation` command wrote.
"""

from __future__ import annotations

import getpass
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import sign_release

from decoy.cli import upgrade as upgrade_mod
from decoy.distribution import key_rotation, release_key, targets
from tests.conftest import ReleasePins, public_pem
from tests.unit.distribution._channel import DOC_URL, TARGET, Channel

PASSPHRASE = "throwaway-pass"
ISSUED = "2027-03-01T00:00:00Z"


def encrypted_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(PASSPHRASE.encode()),
    )


def plain_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


@dataclass
class Client:
    """One installed runtime: its home, the pins its build ships and the channel view of its home."""

    channel: Channel
    main_pin: Path
    backup_pin: Path
    bin_dir: Path

    def pin(self, key: Ed25519PrivateKey) -> None:
        """Ship a build that pins ``key`` as its main release key."""
        self.main_pin.write_text(public_pem(key), encoding="utf-8")


class Rig:
    """The release tree (signer side) and the clients that run `decoy upgrade` against it."""

    def __init__(
        self,
        pins: ReleasePins,
        tmp: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self.pins, self.tmp, self._mp = pins, tmp, monkeypatch
        self.publisher = Channel(pins, tmp, tmp / "publisher_home")
        self.backup_enc = tmp / "B.enc"
        self.backup_enc.write_bytes(encrypted_pem(pins.b))
        monkeypatch.setattr(sign_release, "_now_utc", lambda: ISSUED)
        monkeypatch.setattr(upgrade_mod, "__version__", "0.0.1")
        monkeypatch.setattr(targets, "detect_target", lambda: TARGET)

    # ------------------------------------------------------------------ signer side
    def _signer_side(self) -> None:
        self._mp.setattr(release_key, "_KEY_FILE", self.pins.main_file)
        self._mp.setattr(release_key, "_BACKUP_KEY_FILE", self.pins.backup_file)

    def pub(self, name: str, key: Ed25519PrivateKey) -> Path:
        path = self.tmp / name
        path.write_text(public_pem(key), encoding="utf-8")
        return path

    def rotate(
        self,
        new_key: Ed25519PrivateKey,
        epoch: int,
        *,
        backup: Path | None = None,
        revoke: list[Path] | None = None,
        extra: list[str] | None = None,
    ) -> int:
        """Run the real `rotation` command. By default it revokes the committed main pin file."""
        self._signer_side()
        new = self.pub(f"new-main-{epoch}.pub", new_key)
        argv = ["rotation", "--backup-key-file", str(backup or self.backup_enc)]
        argv += ["--new-main-pub", str(new), "--epoch", str(epoch)]
        for path in revoke if revoke is not None else [self.pins.main_file]:
            argv += ["--revoke-pub", str(path)]
        return sign_release.main(argv + (extra or []))

    def commit_main_pin(self, key: Ed25519PrivateKey) -> None:
        """The owner's commit after a rotation: the new key becomes the main pin."""
        self.pins.main_file.write_text(public_pem(key), encoding="utf-8")

    def release_problems(self) -> list[str]:
        """The release check of the committed pins and statement; an empty list is a good set."""
        return key_rotation.check_release_pins(
            self.pins.main_file.read_text(encoding="utf-8"),
            self.pins.backup_file.read_text(encoding="utf-8"),
            key_rotation.committed_statement_bytes(),
        )

    def publish(self, signer: Ed25519PrivateKey, *, version: str, serial: int) -> dict[str, Any]:
        """Serve a version document built by `vd.build_document` (which embeds the committed
        statement by itself) and a bundle, both signed by ``signer``; the document signature is
        made with `sign_bytes`. Returns the parsed document."""
        self._signer_side()
        self.publisher.publish(signer, version=version, serial=serial)
        data = self.publisher.served[DOC_URL]
        self.publisher.served[DOC_URL + ".sig"] = sign_release.sign_bytes(data, signer).encode()
        document = json.loads(data)
        assert document.get("key_rotation") == key_rotation.committed_statement()
        return document

    # ------------------------------------------------------------------ client side
    def client(self, name: str, main: Ed25519PrivateKey, home: Path | None = None) -> Client:
        """A runtime pinning ``main``, with its own home (or an existing ``home``) and its own
        launcher folder, so one client's upgrade never rewrites another's launcher."""
        if home is None:
            home = self.tmp / f"home-{name}"
            home.mkdir()
        backup_pin = self.tmp / f"backup-pin-{name}.pem"
        shutil.copyfile(self.pins.backup_file, backup_pin)
        main_pin = self.tmp / f"main-pin-{name}.pem"
        view = Channel(self.pins, self.tmp, home, served=self.publisher.served)
        client = Client(view, main_pin, backup_pin, self.tmp / f"bin-{name}")
        client.pin(main)
        return client

    def runtime(
        self, client: Client, main: Ed25519PrivateKey, backup: Ed25519PrivateKey, name: str
    ) -> Client:
        """Another build installed over the same home, with its own pins."""
        main_pin = self.tmp / f"main-pin-{name}.pem"
        backup_pin = self.tmp / f"backup-pin-{name}.pem"
        backup_pin.write_text(public_pem(backup), encoding="utf-8")
        runtime = Client(client.channel, main_pin, backup_pin, client.bin_dir)
        runtime.pin(main)
        return runtime

    def use(self, client: Client) -> Channel:
        """Make ``client`` the running runtime: its home, its pins, the shared channel."""
        home = client.channel.home
        self._mp.setenv("DECOY_HOME", str(home))
        self._mp.setenv("DECOY_BIN_DIR", str(client.bin_dir))
        self._mp.setattr(upgrade_mod, "_managed_home", lambda: home)
        self._mp.setattr(upgrade_mod, "_fetch", client.channel.fetch)
        self._mp.setattr(release_key, "_KEY_FILE", client.main_pin)
        self._mp.setattr(release_key, "_BACKUP_KEY_FILE", client.backup_pin)
        return client.channel

    def run(self, client: Client, *args: str):
        return self.use(client).run(*args)

    def error(self, client: Client, *args: str) -> dict[str, Any]:
        return self.use(client).error(*args)


@pytest.fixture(autouse=True)
def _signing_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backup passphrase is answered, and neither signing variable is set (4.11 case 1)."""
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": PASSPHRASE)
    for name in ("DECOY_RELEASE_KEY_PEM", "DECOY_RELEASE_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def rig(release_pins: ReleasePins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    return Rig(release_pins, tmp_path, monkeypatch)
