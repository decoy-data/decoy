"""AT-V1: the commands in `docs/install.md` work as written, against a signed fixture release.

Two checks run the guide's own text (read from the file, with only the host and the placeholders
swapped), so a doc edit that breaks a command turns them red:

* the offline install, from a directory that holds only the five release files, in a network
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
import re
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
    stage_release_files,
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
    files = stage_release_files(ch, VERSION, tmp_path / "release-files")

    command = guide_install_command("Offline / air-gapped install", VERSION)
    env = install_env(ch)
    done = run_offline(command, files, env)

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


def _profile_env(ch: Channel, origin: str, shell: str) -> dict[str, str]:
    """Install env with PATH editing on, temp HOME/ZDOTDIR/XDG_CONFIG_HOME, launcher dir off PATH."""
    env = install_env(ch)
    env.pop("DECOY_NO_MODIFY_PATH")
    env["DECOY_VERSION_URL"] = f"{origin}/cli/version.json"
    env["SHELL"] = shell
    return env


def _source_line(env: dict[str, str]) -> str:
    env_file = Path(env["DECOY_HOME"]).resolve() / "env"
    return f"if [ -f '{env_file}' ]; then . '{env_file}'; fi"


def _lines_of(path: Path, line: str) -> int:
    return path.read_text().splitlines().count(line) if path.exists() else 0


def _reinstall(work: Path, env: dict[str, str], origin: str) -> subprocess.CompletedProcess[str]:
    """The installer refuses to overwrite a runtime, so clear it and keep the profile."""
    shutil.rmtree(env["DECOY_HOME"], ignore_errors=True)
    shutil.rmtree(env["DECOY_BIN_DIR"], ignore_errors=True)
    return _run_in(work, env, origin, _quick_install_command())


def _snapshot(home: Path) -> dict[str, bytes]:
    """Every regular file under HOME, by relative path, for a before/after comparison."""
    return {
        str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()
    }


@pytest.fixture
def work(loopback_release):
    ch, origin = loopback_release
    path = ch.tmp / "empty"
    path.mkdir()
    return ch, origin, path


@pytest.mark.parametrize(("shell", "rc"), [("/bin/bash", ".bashrc"), ("/usr/bin/zsh", ".zshrc")])
def test_install_appends_one_line_and_a_second_run_adds_none(work, shell, rc):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, shell)
    profile = Path(env["HOME"]) / rc

    first = _run_in(cwd, env, origin, _quick_install_command())
    _reinstall(cwd, env, origin)

    assert _lines_of(profile, _source_line(env)) == 1
    assert str(Path(env["DECOY_HOME"]) / "env") in first.stderr
    text = (Path(env["DECOY_HOME"]) / "env").read_text()
    assert str(Path(env["DECOY_BIN_DIR"])) in text and "case" in text


def test_uninstall_never_writes_a_startup_file_and_names_the_ones_with_the_line(work):
    ch, origin, cwd = work
    for shell, files in (("/bin/bash", (".bashrc", ".profile")), ("/usr/bin/zsh", (".zshrc",))):
        env = _profile_env(ch, origin, shell)
        home = Path(env["HOME"])
        _run_in(cwd, env, origin, _quick_install_command())
        after_install = _snapshot(home)

        done = _run_in(cwd, env, origin, _uninstall_command())

        assert _snapshot(home) == after_install
        for name in files:
            assert str(home / name) in done.stdout
        assert _source_line(env) in done.stdout
        shutil.rmtree(home)
        home.mkdir()


def test_the_env_file_adds_the_launcher_dir_once(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    _run_in(cwd, env, origin, _quick_install_command())
    env_file, bindir = Path(env["DECOY_HOME"]) / "env", env["DECOY_BIN_DIR"]

    def path_after(prefix: str) -> str:
        done = subprocess.run(
            ["sh", "-c", f'PATH="{prefix}"; . "{env_file}"; . "{env_file}"; echo "$PATH"'],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    assert path_after("/usr/bin") == f"{bindir}:/usr/bin"
    assert path_after(f"/usr/bin:{bindir}") == f"/usr/bin:{bindir}"


def test_an_env_file_that_is_not_ours_is_left_alone_and_no_startup_file_changes(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])
    (home / ".bashrc").write_bytes(b"export A=1\n")
    runtime = Path(env["DECOY_HOME"])
    runtime.mkdir(parents=True)
    (runtime / "env").write_bytes(b"# someone else\n")
    before = _snapshot(home)

    done = _run_in(cwd, env, origin, _quick_install_command())

    assert (runtime / "env").read_bytes() == b"# someone else\n"
    assert _snapshot(home) == before
    assert "export PATH=" in done.stderr
    assert not re.search(r"delete|again|rerun", done.stderr)


def test_an_env_directory_gets_nothing_inside_and_no_startup_file_changes(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])
    runtime = Path(env["DECOY_HOME"])
    (runtime / "env").mkdir(parents=True)

    done = _run_in(cwd, env, origin, _quick_install_command())

    assert list((runtime / "env").iterdir()) == []
    assert _snapshot(home) == {}
    assert "export PATH=" in done.stderr


def test_a_newline_in_zdotdir_or_decoy_home_changes_no_startup_file(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/usr/bin/zsh")
    home = Path(env["HOME"])
    keep = ch.tmp / "zd\nx"
    keep.mkdir()
    (keep / ".zshrc").write_bytes(b"export KEEP=1\n")
    env["ZDOTDIR"] = str(keep)
    before = {p: p.read_bytes() for p in keep.iterdir()}

    done = _run_in(cwd, env, origin, _quick_install_command())
    _run_in(cwd, env, origin, _uninstall_command())

    assert {p: p.read_bytes() for p in keep.iterdir()} == before
    assert _snapshot(home) == {}
    assert "export PATH=" in done.stderr

    # The fixture runtime cannot install into a folder with a newline, so only uninstall runs here.
    env = _profile_env(ch, origin, "/bin/bash")
    nl_home = ch.tmp / "h\nexport KEEP=1\n"
    nl_home.mkdir()
    (nl_home / ".install.lock").write_text("")  # the sign that an install made this folder
    env["DECOY_HOME"] = str(nl_home)
    (home / ".bashrc").write_bytes(b"export A=1\n")
    before = _snapshot(home)
    _run_in(cwd, env, origin, _uninstall_command(), expect=1)  # a newline path is refused
    assert _snapshot(home) == before
    assert (nl_home / ".install.lock").exists()


def test_a_trailing_newline_in_the_bin_dir_changes_no_startup_file(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    env["DECOY_BIN_DIR"] = f"{ch.tmp / 'bin'}\n"
    home = Path(env["HOME"])

    done = _run_in(cwd, env, origin, _quick_install_command())

    assert _snapshot(home) == {} and not (Path(env["DECOY_HOME"]) / "env").exists()
    assert "export PATH=" in done.stderr


@pytest.mark.parametrize(
    ("existing", "gets"),
    [
        ((".profile",), (".bashrc", ".profile")),
        ((".bash_login", ".profile"), (".bashrc", ".bash_login")),
        ((".bash_profile",), (".bashrc", ".bash_profile")),
        ((), (".bashrc", ".profile")),
    ],
)
def test_bash_gets_the_line_where_a_login_and_an_interactive_shell_read_it(work, existing, gets):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])
    for name in existing:
        (home / name).write_bytes(b"# mine\n")

    _run_in(cwd, env, origin, _quick_install_command())

    dotfiles = {p.name for p in home.iterdir() if p.name.startswith(".b") or p.name == ".profile"}
    with_line = {n for n in dotfiles if _lines_of(home / n, _source_line(env)) == 1}
    assert with_line == set(gets)
    assert dotfiles <= set(existing) | set(gets)
    assert not ({".bash_profile", ".bash_login"} - set(existing)) & dotfiles
    for flag in ("-lc", "-ic"):
        found = subprocess.run(
            ["bash", flag, "command -v decoy"], env=env, capture_output=True, text=True, check=False
        )
        assert found.stdout.strip().endswith("/decoy"), (flag, found.stderr)


def test_the_fish_conf_is_written_and_removed_only_when_ours(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/usr/bin/fish")
    conf = Path(env["XDG_CONFIG_HOME"]) / "fish/conf.d/decoy.fish"

    _run_in(cwd, env, origin, _quick_install_command())
    assert "source" in conf.read_text()
    assert (Path(env["DECOY_HOME"]) / "env.fish").exists()
    _run_in(cwd, env, origin, _uninstall_command())
    assert not conf.exists()


def test_a_user_decoy_fish_is_left_alone_by_install_and_uninstall(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/usr/bin/fish")
    conf = Path(env["XDG_CONFIG_HOME"]) / "fish/conf.d/decoy.fish"
    conf.parent.mkdir(parents=True)
    mine = b"set -gx MY_SETTING 1\n"
    conf.write_bytes(mine)

    done = _run_in(cwd, env, origin, _quick_install_command())
    assert conf.read_bytes() == mine
    assert "set -gx PATH" in done.stderr  # the manual step is printed
    assert not re.search(r"delete|again|rerun", done.stderr)  # and no advice to remove our file
    _run_in(cwd, env, origin, _uninstall_command())
    assert conf.read_bytes() == mine


def test_our_decoy_fish_plus_a_user_line_survives_uninstall(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/usr/bin/fish")
    conf = Path(env["XDG_CONFIG_HOME"]) / "fish/conf.d/decoy.fish"
    _run_in(cwd, env, origin, _quick_install_command())
    conf.write_bytes(conf.read_bytes() + b"set -gx MINE 1\n")
    changed = conf.read_bytes()

    _run_in(cwd, env, origin, _uninstall_command())

    assert conf.read_bytes() == changed


def test_opt_out_and_a_folder_already_on_path_add_nothing(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])

    done = _run_in(cwd, dict(env, DECOY_NO_MODIFY_PATH="1"), origin, _quick_install_command())
    assert _snapshot(home) == {} and not (Path(env["DECOY_HOME"]) / "env").exists()
    assert "export PATH=" in done.stderr

    _run_in(cwd, env, origin, _uninstall_command())
    shutil.rmtree(home)
    home.mkdir()
    onpath = dict(env, PATH=f"{env['DECOY_BIN_DIR']}{os.pathsep}{env['PATH']}")
    _run_in(cwd, onpath, origin, _quick_install_command())
    assert _snapshot(home) == {}


def test_a_profile_with_no_final_newline_keeps_its_bytes_before_our_line(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    profile = Path(env["HOME"]) / ".bashrc"
    mine = b"alias ll='ls -l'\n# decoy is great\nexport EDITOR=vi"
    profile.write_bytes(mine)

    _run_in(cwd, env, origin, _quick_install_command())

    assert profile.read_bytes() == mine + b"\n" + _source_line(env).encode() + b"\n"


def test_a_symlinked_private_profile_keeps_its_link_and_mode(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])
    target = ch.tmp / "dotfiles" / "bashrc"
    target.parent.mkdir()
    target.write_bytes(b"export A=1\n")
    target.chmod(0o600)
    (home / ".bashrc").symlink_to(target)

    _run_in(cwd, env, origin, _quick_install_command())
    assert (home / ".bashrc").is_symlink() and target.stat().st_mode & 0o777 == 0o600
    assert _lines_of(target, _source_line(env)) == 1

    _run_in(cwd, env, origin, _uninstall_command())
    assert (home / ".bashrc").is_symlink() and target.stat().st_mode & 0o777 == 0o600


def test_a_relative_bin_dir_is_written_absolute(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    env["DECOY_BIN_DIR"] = "./bin"
    env["DECOY_HOME"] = "./home"

    _run_in(cwd, env, origin, _quick_install_command())

    text = (cwd / "home" / "env").read_text()
    assert f"'{cwd / 'bin'}'" in text and "'./bin'" not in text
    assert str(cwd / "home" / "env") in (Path(env["HOME"]) / ".bashrc").read_text()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_an_unreadable_profile_keeps_the_install_and_prints_the_fallback(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    rc = Path(env["HOME"]) / ".bashrc"
    rc.write_text("export A=1\n")
    rc.chmod(0)

    done = _run_in(cwd, env, origin, _quick_install_command())

    rc.chmod(0o600)
    assert rc.read_text() == "export A=1\n"
    assert "export PATH=" in done.stderr and VERSION in launcher_version(env)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_one_unwritable_login_profile_reports_the_fallback_for_it(work):
    ch, origin, cwd = work
    env = _profile_env(ch, origin, "/bin/bash")
    home = Path(env["HOME"])
    bp = home / ".bash_profile"
    bp.write_text("export B=1\n")
    bp.chmod(0o400)

    done = _run_in(cwd, env, origin, _quick_install_command())

    assert _lines_of(home / ".bashrc", _source_line(env)) == 1
    assert bp.read_text() == "export B=1\n"
    assert str(bp) in done.stderr and "export PATH=" in done.stderr
