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

import os
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.e2e.install._offline_release import (
    guide_commands,
    guide_install_command,
    install_env,
    launcher_version,
    render_installer,
    require_install_host,
    require_netns,
    run_offline,
    stage_four_files,
)
from tests.e2e.test_install_replace import HOST, Channel

VERSION = "0.2.0"
PUBLIC_ORIGIN = "https://trydecoy.com"


@pytest.fixture(autouse=True)
def _prerequisites() -> None:
    require_install_host()


def test_the_offline_install_command_installs_the_fixture_with_no_network(tmp_path, release_pins):
    require_netns()
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version=VERSION)
    four = stage_four_files(ch, VERSION, tmp_path / "four-files")

    command = guide_install_command("Offline / air-gapped install", VERSION)
    env = install_env(ch)
    done = run_offline(command, four, env)

    assert done.returncode == 0, done.stderr
    assert VERSION in launcher_version(env)


def _uninstall_command() -> str:
    (command,) = guide_commands("Uninstall")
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
    (quick,) = [c for c in guide_commands("Quick install") if c.startswith("curl ")]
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
    render_installer(ch, web / "cli" / "install.sh")
    yield ch, origin
    server.shutdown()


def test_the_quick_install_and_uninstall_commands_work_against_loopback(loopback_release):
    ch, origin = loopback_release
    env = install_env(ch)
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    work = ch.tmp / "empty"
    work.mkdir()

    _run_in(work, env, origin, _quick_install_command())
    assert VERSION in launcher_version(env)

    _run_in(work, env, origin, _uninstall_command())

    home, launcher = Path(env["DECOY_HOME"]), Path(env["DECOY_BIN_DIR"]) / "decoy"
    assert not home.exists()
    assert not launcher.exists()
    assert not launcher.is_symlink()


def test_the_uninstall_command_leaves_an_existing_install_sh_untouched(loopback_release):
    ch, origin = loopback_release
    env = install_env(ch)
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
    env = install_env(ch)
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
    env = install_env(ch)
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
    assert VERSION in launcher_version(env)
    assert (Path(env["DECOY_HOME"]) / "current").exists()


BEGIN, END = "# >>> decoy >>>", "# <<< decoy <<<"


def _profile_env(ch: Channel, origin: str, shell: str) -> dict[str, str]:
    """Install env with a temp HOME, PATH editing on, and the launcher dir off PATH."""
    env = install_env(ch)
    env.pop("DECOY_NO_MODIFY_PATH")
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    env["SHELL"] = shell
    Path(env["HOME"]).mkdir(exist_ok=True)
    return env


def _blocks(path: Path) -> int:
    return path.read_text().count(BEGIN) if path.exists() else 0


@pytest.mark.parametrize(("shell", "rc"), [("/bin/bash", ".bashrc"), ("/usr/bin/zsh", ".zshrc")])
def test_install_adds_one_path_block_and_a_second_run_adds_none(loopback_release, shell, rc):
    ch, origin = loopback_release
    env = _profile_env(ch, origin, shell)
    work = ch.tmp / "empty"
    work.mkdir()
    profile = Path(env["HOME"]) / rc

    first = _run_in(work, env, origin, _quick_install_command())
    # the installer refuses to overwrite an install, so clear the runtime but keep the profile
    shutil.rmtree(env["DECOY_HOME"])
    shutil.rmtree(env["DECOY_BIN_DIR"])
    _run_in(work, env, origin, _quick_install_command())

    assert _blocks(profile) == 1
    text = profile.read_text()
    assert f"export PATH='{env['DECOY_BIN_DIR']}':\"$PATH\"" in text
    assert text.count(END) == 1
    assert str(profile) in first.stderr


def test_install_writes_the_fish_conf_file_with_fish_syntax(loopback_release):
    ch, origin = loopback_release
    env = _profile_env(ch, origin, "/usr/bin/fish")
    work = ch.tmp / "empty"
    work.mkdir()

    _run_in(work, env, origin, _quick_install_command())

    conf = Path(env["HOME"]) / ".config/fish/conf.d/decoy.fish"
    assert f"set -gx PATH '{env['DECOY_BIN_DIR']}' $PATH" in conf.read_text()
    _run_in(work, env, origin, _uninstall_command())
    assert not conf.exists()


def test_opt_out_and_a_folder_already_on_path_add_nothing(loopback_release):
    ch, origin = loopback_release
    work = ch.tmp / "empty"
    work.mkdir()
    env = _profile_env(ch, origin, "/bin/bash")
    profile = Path(env["HOME"]) / ".bashrc"

    out = dict(env, DECOY_NO_MODIFY_PATH="1")
    done = _run_in(work, out, origin, _quick_install_command())
    assert not profile.exists()
    assert "export PATH=" in done.stderr

    _run_in(work, env, origin, _uninstall_command())
    onpath = dict(env, PATH=f"{env['DECOY_BIN_DIR']}{os.pathsep}{env['PATH']}")
    _run_in(work, onpath, origin, _quick_install_command())
    assert not profile.exists()


def test_uninstall_removes_only_the_block_and_keeps_other_lines_byte_identical(loopback_release):
    ch, origin = loopback_release
    env = _profile_env(ch, origin, "/bin/bash")
    work = ch.tmp / "empty"
    work.mkdir()
    profile = Path(env["HOME"]) / ".bashrc"
    mine = b"alias ll='ls -l'\n# keep \xc3\xa9\nexport EDITOR=vi\n"
    profile.write_bytes(mine)
    profile.chmod(0o600)
    _run_in(work, env, origin, _quick_install_command())
    assert _blocks(profile) == 1 and profile.read_bytes().startswith(mine)

    _run_in(work, env, origin, _uninstall_command())

    assert profile.read_bytes() == mine
    assert profile.stat().st_mode & 0o777 == 0o600


def test_an_unwritable_profile_does_not_fail_the_install(loopback_release):
    ch, origin = loopback_release
    env = _profile_env(ch, origin, "/bin/bash")
    work = ch.tmp / "empty"
    work.mkdir()
    home = Path(env["HOME"])
    home.chmod(0o500)
    try:
        done = _run_in(work, env, origin, _quick_install_command())
    finally:
        home.chmod(0o700)
    assert not (home / ".bashrc").exists()
    assert "export PATH=" in done.stderr
