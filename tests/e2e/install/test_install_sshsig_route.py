"""install.sh on the SSHSIG route, end to end, and the paths it hands to first_install.

The real installer runs with the release key injected in both forms and with an `openssl` that
cannot load an Ed25519 key (like stock macOS), so it must pick `ssh-keygen`. The bundle's wrapper
logs any absolute path given to first_install that is not a file at call time, so a path the
installer never wrote (a signature next to the document, say) fails here.
"""

from __future__ import annotations

import re
import shutil
import stat
from pathlib import Path

import pytest

from tests.conftest import ReleasePins, public_pem
from tests.e2e.test_install_replace import HOST, INSTALL_SH, Channel
from tests.unit.distribution._helpers import (
    REAL_SSH_KEYGEN,
    run_signer,
    usable_ssh_keygen,
    write_key,
)

pytestmark = pytest.mark.skipif(
    HOST is None
    or not (shutil.which("curl") and REAL_SSH_KEYGEN and usable_ssh_keygen([REAL_SSH_KEYGEN])),
    reason="needs a supported host target, curl and an ssh-keygen that passes the SSHSIG check",
)


@pytest.fixture
def ch(tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch) -> Channel:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    return Channel(tmp_path, release_pins)


def _sign_both(path: Path, key_file: Path) -> None:
    assert (
        run_signer(
            "sshsig", "--in", str(path), "--out", f"{path}.sshsig", key_file=key_file
        ).returncode
        == 0
    )


def _installer_without_openssl(
    ch: Channel, key_file: Path, name: str = "install_pinned.sh"
) -> tuple[Path, Path]:
    """An install.sh pinned to `key_file`, with no openssl fallback, and a PATH dir holding a LibreSSL stub."""
    pinned = ch.tmp / name
    args = ("--key", str(key_file), "--in", str(INSTALL_SH), "--out", str(pinned))
    assert run_signer("inject-keys", *args).returncode == 0
    text, n = re.subn(r"(?m)^OPENSSL_FALLBACKS=.*$", 'OPENSSL_FALLBACKS=""', pinned.read_text())
    assert n == 1
    pinned.write_text(text)
    shims = ch.tmp / "shims"
    shims.mkdir(exist_ok=True)
    for tool in ("openssl", "openssl3"):
        stub = shims / tool
        stub.write_text(
            'case "$1" in version) echo "LibreSSL 3.3.6";; *) echo "unsupported algorithm" >&2; exit 1;; esac\n'
        )
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return pinned, shims


def test_the_sshsig_route_installs_and_hands_first_install_only_files_it_wrote(ch: Channel) -> None:
    signer = ch.pins.k2
    key_file = write_key(ch.tmp / "release.pem", signer)
    script, shims = _installer_without_openssl(ch, key_file)
    ch.publish(signer)
    tarball = ch.tmp / f"decoy-0.2.0-{HOST}.tar.gz"
    _sign_both(tarball, key_file)
    _sign_both(ch.serve / "version.json", key_file)

    # The shell's own pin comes from the injected installer; this PEM only feeds the bundle's Python.
    run = ch.install(public_pem(signer), script=script, path_dirs=(shims,))

    assert run.returncode == 0, run.stderr
    assert "verifier: sshsig" in run.stderr
    assert "openssl" not in run.stderr.split("verifier:")[1].splitlines()[0]
    assert not (ch.tmp / "fi_paths.log").exists(), (ch.tmp / "fi_paths.log").read_text()
    assert (ch.tmp / "fi_calls.log").exists()


def _seed_replace(ch: Channel) -> None:
    ch.existing_home()
    ch.seed_epoch_two()  # K2 is the main key, K1 is revoked
    ch.publish(ch.pins.k2, serial=7)
    tarball = ch.tmp / f"decoy-0.2.0-{HOST}.tar.gz"
    key_file = write_key(ch.tmp / "release.pem", ch.pins.k2)
    _sign_both(tarball, key_file)
    _sign_both(ch.serve / "version.json", key_file)


def test_replace_with_existing_trust_state_needs_no_openssl_on_the_sshsig_route(
    ch: Channel,
) -> None:
    _seed_replace(ch)
    script, shims = _installer_without_openssl(ch, ch.tmp / "release.pem")

    run = ch.install(public_pem(ch.pins.k2), "--replace", script=script, path_dirs=(shims,))

    assert run.returncode == 0, run.stderr
    assert "verifier: sshsig" in run.stderr
    assert not (ch.tmp / "fi_paths.log").exists()


def test_a_revoked_pin_is_refused_before_download_on_the_sshsig_route(ch: Channel) -> None:
    _seed_replace(ch)
    revoked_key = write_key(ch.tmp / "revoked.pem", ch.pins.k1)
    script, shims = _installer_without_openssl(ch, revoked_key, "install_revoked.sh")

    run = ch.install(
        public_pem(ch.pins.k1), "--replace", script=script, path_dirs=(shims,), stub_curl=True
    )

    assert run.returncode != 0 and "this installer is out of date" in run.stderr
    assert run.curl_calls == 0
