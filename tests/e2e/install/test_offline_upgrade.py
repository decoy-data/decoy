"""AT-O1 to AT-O5: the offline upgrade command in `docs/install.md` works as written.

The command is read from the guide section "Offline / air-gapped upgrade", so a doc edit that
breaks it turns the tests red. Each test installs a signed 0.1.0 fixture with the guide's offline
install command, then runs the guide's upgrade command for 0.2.0 inside a network namespace with no
interface. The release key is a throwaway key made by the test and pinned in the rendered installer.
The rollback runs the real `decoy upgrade --version` entry point in the same namespace and home.

Linux only: it needs `unshare -rn`. Set `AT_V1_STRICT=1` on the test node so a missing prerequisite
fails instead of skipping.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from decoy.distribution import trust_state
from tests.conftest import ReleasePins, public_pem
from tests.e2e.install.test_install_guide_fixture import (
    _guide_commands,
    _install_env,
    _launcher_version,
    _need,
    _render_installer,
)
from tests.e2e.test_install_replace import HOST, REPO_ROOT, Channel, _b64
from tests.unit.distribution._channel import fp

OLD, NEW = "0.1.0", "0.2.0"
UPGRADE_HEADING = "Offline / air-gapped upgrade"
OFFLINE_HEADING = "Offline / air-gapped install"
SETTINGS = b'{"theme":"dark"}\n'

# The real `decoy upgrade` entry point, with the fixture's pins and home. The test interpreter is
# not a managed runtime, so the home it would derive from sys.prefix is given directly.
_ROLLBACK = """\
import os, sys
from pathlib import Path
sys.path.insert(0, os.environ["TEST_DECOY_SRC"])
from decoy.distribution import key_rotation, layout, release_key
release_key._KEY_FILE = Path(os.environ["TEST_MAIN_PIN"])
release_key._BACKUP_KEY_FILE = Path(os.environ["TEST_BACKUP_PIN"])
key_rotation._STATEMENT_FILE = Path(os.environ["TEST_STATEMENT"])
home = Path(os.environ["DECOY_HOME"])
layout.managed_home = lambda: home
from decoy.cli import upgrade
upgrade._managed_home = lambda: home
from decoy.__main__ import app
sys.argv = ["decoy", "upgrade", "--version", sys.argv[1]]
app()
"""


@pytest.fixture(autouse=True)
def _prerequisites() -> None:
    _need(HOST is not None, "this host is not a supported install target")
    _need(sys.platform.startswith("linux"), "needs Linux")
    _need(bool(shutil.which("openssl") and shutil.which("curl")), "needs openssl and curl")
    probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False)
    _need(probe.returncode == 0, "needs `unshare -rn` (an unprivileged network namespace)")


@dataclass
class Host:
    ch: Channel
    env: dict[str, str]
    project: Path

    @property
    def home(self) -> Path:
        return self.ch.home

    def current(self) -> str | None:
        link = self.home / "current"
        return os.readlink(link).rsplit("/", 1)[-1] if link.is_symlink() else None

    def versions(self) -> list[str]:
        folder = self.home / "versions"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def state(self) -> tuple[str | None, list[str], bytes]:
        """The pointer, the slots and the settings: what a refused upgrade must leave alone."""
        return self.current(), self.versions(), (self.home / "settings.json").read_bytes()

    def revoked(self) -> frozenset[str]:
        return trust_state.read_trust_state(self.home).revoked


def _four_files(host: Host, version: str, where: Path) -> Path:
    """The four release files for `version` in a new directory, as the guide says to collect."""
    where.mkdir()
    bundle = f"decoy-{version}-{HOST}.tar.gz"
    _render_installer(host.ch, where / "install.sh")
    for name in (bundle, f"{bundle}.sig"):
        shutil.copy(host.ch.tmp / name, where / name)
    digest = hashlib.sha256((where / bundle).read_bytes()).hexdigest()
    (where / f"{bundle}.sha256").write_text(f"{digest}  {bundle}\n")
    return where


def _guide_command(heading: str, version: str) -> str:
    (command,) = [c for c in _guide_commands(heading) if "install.sh" in c]
    return command.replace("<version>", version).replace("<target>", HOST)


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def _offline(command: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """One guide command in a namespace with no network interface."""
    return _run(["unshare", "-rn", "sh", "-c", command], cwd, env)


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()
    }


@pytest.fixture
def host(tmp_path: Path, release_pins: ReleasePins) -> Host:
    """A host with 0.1.0 installed by the guide's offline install command, and a project folder."""
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version=OLD)
    ch.publish(release_pins.k1, version=NEW)
    env = _install_env(ch)
    env["TEST_STATEMENT"] = str(release_pins.statement_file)
    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    (project / "pipeline.decoy").write_text("# project file\n")
    (project / "data" / "people.csv").write_bytes(b"id,name\n1,A\n")
    (project / "settings.json").write_text('{"project":true}\n')
    host = Host(ch, env, project)

    first = _four_files(host, OLD, tmp_path / "first")
    done = _offline(_guide_command(OFFLINE_HEADING, OLD), first, env)
    assert done.returncode == 0, done.stderr
    (ch.home / "settings.json").write_bytes(SETTINGS)
    unrelated = trust_state.Decision(
        public_pem(release_pins.k1), 2, frozenset({fp(Ed25519PrivateKey.generate())})
    )
    trust_state.write_trust_state(ch.home, unrelated, latest=OLD, document_serial=3)
    return host


def _next_release(host: Host) -> Path:
    return _four_files(host, NEW, host.ch.tmp / "second")


# ------------------------------------------------------------------ AT-O1
def test_the_guide_upgrade_command_moves_current_and_keeps_the_old_version(host: Host) -> None:
    revoked = host.revoked()
    assert revoked
    assert host.current() == OLD

    done = _offline(_guide_command(UPGRADE_HEADING, NEW), _next_release(host), host.env)

    assert done.returncode == 0, done.stderr
    assert host.current() == NEW
    assert OLD in host.versions() and NEW in host.versions()
    assert (host.home / "settings.json").read_bytes() == SETTINGS
    assert host.revoked() == revoked
    assert NEW in _launcher_version(host.env)


# ------------------------------------------------------------------ AT-O2
def _flip_byte(bundle: Path) -> None:
    raw = bytearray(bundle.read_bytes())
    raw[len(raw) // 2] ^= 0x01
    bundle.write_bytes(bytes(raw))


def _flip_and_refresh_checksum(bundle: Path) -> None:
    """A tampered bundle whose sidecar was recomputed, so only the signature can refuse it."""
    _flip_byte(bundle)
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    bundle.with_name(bundle.name + ".sha256").write_text(f"{digest}  {bundle.name}\n")


@pytest.mark.parametrize(
    ("tamper", "refusal"),
    [(_flip_byte, "checksum MISMATCH"), (_flip_and_refresh_checksum, "signature INVALID")],
    ids=["checksum", "signature"],
)
def test_a_flipped_byte_is_refused_and_nothing_changes(
    host: Host, tamper: Callable[[Path], None], refusal: str
) -> None:
    where = _next_release(host)
    tamper(where / f"decoy-{NEW}-{HOST}.tar.gz")
    before = host.state()

    done = _offline(_guide_command(UPGRADE_HEADING, NEW), where, host.env)

    assert done.returncode != 0
    assert refusal in done.stderr
    assert host.state() == before
    assert not any(v.startswith(".incoming") for v in host.versions())


# ------------------------------------------------------------------ AT-O3
@pytest.mark.parametrize("suffix", [".sig", ".sha256"])
def test_a_missing_sidecar_is_refused_and_nothing_changes(host: Host, suffix: str) -> None:
    where = _next_release(host)
    (where / f"decoy-{NEW}-{HOST}.tar.gz{suffix}").unlink()
    before = host.state()

    done = _offline(_guide_command(UPGRADE_HEADING, NEW), where, host.env)

    assert done.returncode != 0
    assert "sidecars" in done.stderr
    assert host.state() == before
    assert not any(v.startswith(".incoming") for v in host.versions())


# ------------------------------------------------------------------ AT-O4
def test_a_bundle_signed_by_another_key_is_refused_before_placement(host: Host) -> None:
    where = _next_release(host)
    bundle = where / f"decoy-{NEW}-{HOST}.tar.gz"
    other = Ed25519PrivateKey.generate()
    bundle.with_name(bundle.name + ".sig").write_text(_b64(other.sign(bundle.read_bytes())))
    before = host.state()

    done = _offline(_guide_command(UPGRADE_HEADING, NEW), where, host.env)

    assert done.returncode != 0
    assert "signature INVALID" in done.stderr
    assert host.state() == before
    assert NEW not in host.versions()
    assert not any(v.startswith(".incoming") for v in host.versions())


# ------------------------------------------------------------------ AT-O5
def _rollback(host: Host, version: str) -> subprocess.CompletedProcess[str]:
    argv = ["unshare", "-rn", sys.executable, "-I", "-B", "-c", _ROLLBACK, version]
    return _run(argv, REPO_ROOT, host.env)


def test_a_rollback_with_no_network_activates_the_retained_version(host: Host) -> None:
    project = _snapshot(host.project)
    upgraded = _offline(_guide_command(UPGRADE_HEADING, NEW), _next_release(host), host.env)
    assert upgraded.returncode == 0, upgraded.stderr
    assert host.current() == NEW
    assert _snapshot(host.project) == project

    done = _rollback(host, OLD)

    assert done.returncode == 0, done.stdout + done.stderr
    assert host.current() == OLD
    assert NEW in host.versions()
    assert OLD in _launcher_version(host.env)
    assert (host.home / "settings.json").read_bytes() == SETTINGS
    assert _snapshot(host.project) == project


def test_the_project_snapshot_sees_a_write_made_while_a_command_runs(host: Host) -> None:
    """Non-vacuity for AT-O5: a write into the project during a command changes the snapshot."""
    before = _snapshot(host.project)

    done = _offline(f'echo x >> "{host.project / "data" / "people.csv"}"', host.project, host.env)

    assert done.returncode == 0
    assert _snapshot(host.project) != before
