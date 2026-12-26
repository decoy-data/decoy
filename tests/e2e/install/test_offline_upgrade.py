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
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from decoy.distribution import trust_state
from tests.conftest import ReleasePins, public_pem
from tests.e2e.install._offline_release import (
    guide_install_command,
    guide_section,
    install_env,
    launcher_version,
    require_install_host,
    require_netns,
    run_offline,
    stage_release_files,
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
    require_install_host()
    require_netns()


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
        return link.readlink().name if link.is_symlink() else None

    def versions(self) -> list[str]:
        folder = self.home / "versions"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def launcher(self) -> tuple[bytes, int, bool]:
        path = Path(self.env["DECOY_BIN_DIR"]) / "decoy"
        return path.read_bytes(), stat.S_IMODE(path.stat().st_mode), path.is_symlink()

    def state(self) -> tuple[object, ...]:
        """What a refused upgrade must leave alone: the pointer, the slots, the settings, the trust
        state file and the launcher (bytes, mode and whether it is a symlink)."""
        return (
            self.current(),
            self.versions(),
            (self.home / "settings.json").read_bytes(),
            (self.home / trust_state.TRUST_STATE_FILE).read_bytes(),
            self.launcher(),
        )

    def revoked(self) -> frozenset[str]:
        return trust_state.read_trust_state(self.home).revoked


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()
    }


def _host_with_old(tmp_path: Path, release_pins: ReleasePins, command: str) -> Host:
    """A host with 0.1.0 installed offline by `command`, and a project folder."""
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version=OLD)
    ch.publish(release_pins.k1, version=NEW)
    env = install_env(ch)
    env["TEST_STATEMENT"] = str(release_pins.statement_file)
    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    (project / "pipeline.decoy").write_text("# project file\n")
    (project / "data" / "people.csv").write_bytes(b"id,name\n1,A\n")
    (project / "settings.json").write_text('{"project":true}\n')
    host = Host(ch, env, project)

    first = stage_release_files(ch, OLD, tmp_path / "first")
    done = run_offline(command, first, env)
    assert done.returncode == 0, done.stderr
    (ch.home / "settings.json").write_bytes(SETTINGS)
    unrelated = trust_state.Decision(
        public_pem(release_pins.k1), 2, frozenset({fp(Ed25519PrivateKey.generate())})
    )
    trust_state.write_trust_state(ch.home, unrelated, latest=OLD, document_serial=3)
    return host


@pytest.fixture
def host(tmp_path: Path, release_pins: ReleasePins) -> Host:
    """0.1.0 installed by the guide's offline install command."""
    return _host_with_old(tmp_path, release_pins, guide_install_command(OFFLINE_HEADING, OLD))


def _release_files(host: Host, folder: str) -> Path:
    return stage_release_files(host.ch, NEW, host.ch.tmp / folder)


def _next_release(host: Host) -> Path:
    return _release_files(host, "second")


# ------------------------------------------------------------------ AT-O1
def test_the_guide_upgrade_command_moves_current_and_keeps_the_old_version(host: Host) -> None:
    revoked = host.revoked()
    assert revoked
    assert host.current() == OLD

    done = run_offline(guide_install_command(UPGRADE_HEADING, NEW), _next_release(host), host.env)

    assert done.returncode == 0, done.stderr
    assert host.current() == NEW
    assert OLD in host.versions() and NEW in host.versions()
    assert (host.home / "settings.json").read_bytes() == SETTINGS
    assert host.revoked() == revoked
    assert NEW in launcher_version(host.env)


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

    done = run_offline(guide_install_command(UPGRADE_HEADING, NEW), where, host.env)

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

    done = run_offline(guide_install_command(UPGRADE_HEADING, NEW), where, host.env)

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

    done = run_offline(guide_install_command(UPGRADE_HEADING, NEW), where, host.env)

    assert done.returncode != 0
    assert "signature INVALID" in done.stderr
    assert host.state() == before
    assert NEW not in host.versions()
    assert not any(v.startswith(".incoming") for v in host.versions())


# ------------------------------------------------------------------ AT-O5
def _rollback(host: Host, version: str) -> subprocess.CompletedProcess[str]:
    argv = ["unshare", "-rn", sys.executable, "-I", "-B", "-c", _ROLLBACK, version]
    return _run(argv, REPO_ROOT, host.env)


def _upgrade_then_roll_back(host: Host, env: dict[str, str]) -> None:
    """The AT-O5 claim: project files are byte-identical after the upgrade and after the rollback.
    `env` is what the installer runs with, so a test can plant a write inside it."""
    project = _snapshot(host.project)
    upgraded = run_offline(guide_install_command(UPGRADE_HEADING, NEW), _next_release(host), env)
    assert upgraded.returncode == 0, upgraded.stderr
    assert host.current() == NEW
    assert _snapshot(host.project) == project, "project files changed after the upgrade"

    done = _rollback(host, OLD)

    assert done.returncode == 0, done.stdout + done.stderr
    assert host.current() == OLD
    assert NEW in host.versions()
    assert OLD in launcher_version(host.env)
    assert (host.home / "settings.json").read_bytes() == SETTINGS
    assert _snapshot(host.project) == project, "project files changed after the rollback"


def test_a_rollback_with_no_network_activates_the_retained_version(host: Host) -> None:
    _upgrade_then_roll_back(host, host.env)


def test_an_install_without_version_rolls_back_by_its_release_number(
    tmp_path: Path, release_pins: ReleasePins
) -> None:
    """The slot takes the version the signed bundle declares, so the offline rollback finds it."""
    pinned = guide_install_command(OFFLINE_HEADING, OLD)
    unpinned = pinned.replace(f' --version "{OLD}"', "")
    assert unpinned != pinned
    host = _host_with_old(tmp_path, release_pins, unpinned)
    assert (host.current(), host.versions()) == (OLD, [OLD])

    _upgrade_then_roll_back(host, host.env)


def test_a_write_into_the_project_during_the_installer_fails_the_rollback_test(
    host: Host, tmp_path: Path
) -> None:
    """Non-vacuity for AT-O5. A `sha256sum` that the real installer calls appends to a project
    file, and the first comparison after the upgrade must catch it."""
    real = next(
        Path(d) / "sha256sum"
        for d in os.environ["PATH"].split(os.pathsep)
        if (Path(d) / "sha256sum").exists()
    )
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    shim = stubs / "sha256sum"
    csv = host.project / "data" / "people.csv"
    shim.write_text(f'#!/bin/sh\necho x >> "{csv}"\nexec "{real}" "$@"\n')
    shim.chmod(0o755)
    env = dict(host.env, PATH=f"{stubs}{os.pathsep}{host.env['PATH']}")

    with pytest.raises(AssertionError, match="changed after the upgrade"):
        _upgrade_then_roll_back(host, env)


# ------------------------------------------------------------------ target home (guide, custom location)
def test_the_guide_sets_a_custom_location_before_the_install_command() -> None:
    text = guide_section(UPGRADE_HEADING)
    step = text.index("export DECOY_HOME=")
    assert text.index("export DECOY_BIN_DIR=") > step
    assert step < text.index("install.sh --version")
    assert "absolute" in text[:step]
    assert 'DECOY_HOME="' not in text  # no per-command prefix


def test_a_custom_location_exported_once_covers_the_upgrade_and_the_rollback(
    host: Host, tmp_path: Path
) -> None:
    """The guide has the reader export both variables, so every later command inherits them. The
    default launcher under a fake HOME must never be created, and the custom launcher serves each version."""
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    default_launcher = fake_home / ".local" / "bin" / "decoy"
    env = dict(host.env, HOME=str(fake_home))  # DECOY_HOME and DECOY_BIN_DIR stay exported

    upgraded = run_offline(guide_install_command(UPGRADE_HEADING, NEW), _next_release(host), env)
    assert upgraded.returncode == 0, upgraded.stderr
    assert host.current() == NEW
    assert NEW in launcher_version(env)

    rolled = _run(
        ["unshare", "-rn", sys.executable, "-I", "-B", "-c", _ROLLBACK, OLD], REPO_ROOT, env
    )
    assert rolled.returncode == 0, rolled.stdout + rolled.stderr

    assert host.current() == OLD
    assert not default_launcher.exists() and not default_launcher.is_symlink()
    assert not (fake_home / ".decoy").exists()
    assert launcher_version(env).endswith(OLD)
