"""AT-V1: the commands in `docs/install.md` work as written, against a signed fixture release.

Two checks run the guide's own text (read from the file, with only the host and the placeholders
swapped), so a doc edit that breaks a command turns them red:

* the offline install, from a directory that holds only the four release files, in a network
  namespace with no interface at all;
* the piped quick install, then the guide's uninstall, against a loopback copy of the release
  host. `DECOY_VERSION_URL` points at the same loopback origin, because the installer reads
  `version.json` independently of the URL the shell downloaded the script from.

The fixture release is signed by a throwaway key and the installer is rendered with that key
pinned (`sign_release inject-keys`). Linux only: the offline check needs `unshare -rn`.
Set `AT_V1_STRICT=1` on the test node so a missing prerequisite fails instead of skipping.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import decoy
from tests.e2e.test_install_replace import HOST, INSTALL_SH, REPO_ROOT, Channel
from tests.unit.distribution._helpers import write_key

GUIDE = REPO_ROOT / "docs" / "install.md"
VERSION = "0.2.0"
PUBLIC_ORIGIN = "https://trydecoy.com"
STRICT = os.environ.get("AT_V1_STRICT") == "1"


def _need(ok: bool, why: str) -> None:
    """A missing prerequisite skips, except under AT_V1_STRICT=1 where it fails."""
    if not ok:
        (pytest.fail if STRICT else pytest.skip)(why)


@pytest.fixture(autouse=True)
def _prerequisites() -> None:
    _need(HOST is not None, "this host is not a supported install target")
    _need(sys.platform.startswith("linux"), "needs Linux")
    _need(bool(shutil.which("openssl") and shutil.which("curl")), "needs openssl and curl")


def _guide_commands(heading: str) -> list[str]:
    """The shell lines of the fenced `sh` blocks under one `##` heading of the guide."""
    text = GUIDE.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## )", text, re.M | re.S)
    assert match, f"guide section {heading!r} not found"
    blocks = re.findall(r"```sh\n(.*?)```", match.group(1), re.S)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def _render_installer(ch: Channel, out: Path) -> None:
    """The release installer with the fixture key pinned in both forms."""
    key_file = write_key(ch.tmp / "release_key.pem", ch.pins.k1)
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "packaging_tools.sign_release",
            "inject-keys",
            "--key",
            str(key_file),
            "--in",
            str(INSTALL_SH),
            "--out",
            str(out),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def _install_env(ch: Channel) -> dict[str, str]:
    """The disposable install home and the seams the fixture bundle's interpreter wrapper reads."""
    env = dict(
        os.environ,
        DECOY_HOME=str(ch.tmp / "home"),
        DECOY_BIN_DIR=str(ch.tmp / "bin"),
        TEST_DECOY_SRC=str(Path(decoy.__file__).resolve().parent.parent),
        TEST_MAIN_PIN=str(ch.pins.main_file),
        TEST_BACKUP_PIN=str(ch.pins.backup_file),
    )
    for name in ("DECOY_LOCAL_BUNDLE", "DECOY_VERSION_URL", "DECOY_BUNDLE_BASE"):
        env.pop(name, None)
    return env


def _launcher_version(env: dict[str, str]) -> str:
    done = subprocess.run(
        [str(Path(env["DECOY_BIN_DIR"]) / "decoy"), "--version"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_the_offline_install_command_installs_the_fixture_with_no_network(tmp_path, release_pins):
    no_netns = subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False)
    _need(no_netns.returncode == 0, "needs `unshare -rn` (an unprivileged network namespace)")
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version=VERSION)
    four = tmp_path / "four-files"
    four.mkdir()
    bundle = f"decoy-{VERSION}-{HOST}.tar.gz"
    _render_installer(ch, four / "install.sh")
    for name in (bundle, f"{bundle}.sig"):
        shutil.copy(tmp_path / name, four / name)
    digest = hashlib.sha256((four / bundle).read_bytes()).hexdigest()
    (four / f"{bundle}.sha256").write_text(f"{digest}  {bundle}\n")
    assert sorted(p.name for p in four.iterdir()) == sorted(
        ["install.sh", bundle, f"{bundle}.sig", f"{bundle}.sha256"]
    )

    (command,) = [c for c in _guide_commands("Offline / air-gapped install") if "install.sh" in c]
    command = command.replace("<version>", VERSION).replace("<target>", HOST)
    env = _install_env(ch)
    done = subprocess.run(
        ["unshare", "-rn", "sh", "-c", command],
        cwd=four,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert VERSION in _launcher_version(env)


def _uninstall_command() -> str:
    (command,) = _guide_commands("Uninstall")
    return command


def _run_in(
    work: Path, env: dict[str, str], origin: str, command: str, *, expect: int = 0
) -> subprocess.CompletedProcess[str]:
    """Run one guide command in `work`, with the public host swapped for the loopback origin."""
    done = subprocess.run(
        ["sh", "-c", command.replace(PUBLIC_ORIGIN, origin)],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == expect, f"{command}\n{done.stderr}"
    return done


def _quick_install_command() -> str:
    (quick,) = [c for c in _guide_commands("Quick install") if c.startswith("curl ")]
    return quick


@pytest.fixture
def loopback_release(tmp_path, release_pins):
    """A signed fixture release served from loopback at the guide's `/cli/` paths."""
    ch = Channel(tmp_path, release_pins)
    web = tmp_path / "web"
    (web / "cli").mkdir(parents=True)
    handler = partial(SimpleHTTPRequestHandler, directory=str(web))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_address[1]}"
    ch.publish(release_pins.k1, version=VERSION, url_base=f"{origin}/cli")
    bundle = f"decoy-{VERSION}-{HOST}.tar.gz"
    for name in (bundle, f"{bundle}.sig"):
        shutil.copy(tmp_path / name, web / "cli" / name)
    for name in ("version.json", "version.json.sig"):
        shutil.copy(ch.serve / name, web / "cli" / name)
    _render_installer(ch, web / "cli" / "install.sh")
    yield ch, origin
    server.shutdown()


def test_the_quick_install_and_uninstall_commands_work_against_loopback(loopback_release):
    ch, origin = loopback_release
    env = _install_env(ch)
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    work = ch.tmp / "empty"
    work.mkdir()

    _run_in(work, env, origin, _quick_install_command())
    assert VERSION in _launcher_version(env)

    _run_in(work, env, origin, _uninstall_command())

    home, launcher = Path(env["DECOY_HOME"]), Path(env["DECOY_BIN_DIR"]) / "decoy"
    assert not home.exists()
    assert not launcher.exists()
    assert not launcher.is_symlink()


def test_the_uninstall_command_leaves_an_existing_install_sh_untouched(loopback_release):
    ch, origin = loopback_release
    env = _install_env(ch)
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    work = ch.tmp / "reader"
    work.mkdir()
    mine = b"#!/bin/sh\necho this file is mine\n"
    (work / "install.sh").write_bytes(mine)
    _run_in(work, env, origin, _quick_install_command())

    _run_in(work, env, origin, _uninstall_command())

    assert (work / "install.sh").read_bytes() == mine
    assert sorted(p.name for p in work.iterdir()) == ["install.sh"]
    assert not Path(env["DECOY_HOME"]).exists()


def test_the_uninstall_command_honours_relative_install_settings(loopback_release):
    ch, origin = loopback_release
    env = _install_env(ch)
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    env["DECOY_HOME"] = "./home"
    env["DECOY_BIN_DIR"] = "./bin"
    work = ch.tmp / "relative"
    work.mkdir()
    _run_in(work, env, origin, _quick_install_command())
    assert (work / "bin" / "decoy").exists()

    _run_in(work, env, origin, _uninstall_command())

    assert not (work / "bin" / "decoy").exists()
    assert not (work / "bin" / "decoy").is_symlink()
    assert not (work / "home").exists()


def test_a_failed_download_keeps_its_status_cleans_up_and_leaves_the_install(loopback_release):
    ch, origin = loopback_release
    env = _install_env(ch)
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    work = ch.tmp / "failing"
    work.mkdir()
    _run_in(work, env, origin, _quick_install_command())

    # A curl that fails like an HTTP error (22) and records where the guide told it to write.
    stubs, log = ch.tmp / "stubs", ch.tmp / "curl-target.log"
    stubs.mkdir()
    (stubs / "curl").write_text(
        f'#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && echo "$2" >> "{log}"; shift; done\nexit 22\n'
    )
    (stubs / "curl").chmod(0o755)
    failing = dict(env, PATH=f"{stubs}{os.pathsep}{env['PATH']}")

    _run_in(work, failing, origin, _uninstall_command(), expect=22)

    (target,) = log.read_text().split()
    assert target.endswith("/install.sh")
    assert not Path(target).parent.exists()
    assert VERSION in _launcher_version(env)
    assert (Path(env["DECOY_HOME"]) / "current").exists()
