"""Shared setup for the install-guide tests that run a signed fixture release offline.

One place builds the five release files the guide tells a user to collect, reads a command out of
the guide, and runs it in a network namespace with no interface. A change to the offline release
format is one edit here. Used by `test_install_guide_fixture.py` and `test_offline_upgrade.py`.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import decoy
from tests.e2e.test_install_replace import HOST, INSTALL_SH, REPO_ROOT, Channel
from tests.guarded_rm import GuardedRm
from tests.unit.distribution._helpers import profile_isolation, run_signer, write_key

GUIDE = REPO_ROOT / "docs" / "install.md"
STRICT = os.environ.get("AT_V1_STRICT") == "1"


def need(ok: bool, why: str) -> None:
    """A missing prerequisite skips, except under AT_V1_STRICT=1 where it fails."""
    if not ok:
        (pytest.fail if STRICT else pytest.skip)(why)


def require_install_host() -> None:
    """The prerequisites of every install guide test."""
    need(HOST is not None, "this host is not a supported install target")
    need(sys.platform.startswith("linux"), "needs Linux")
    need(bool(shutil.which("openssl") and shutil.which("curl")), "needs openssl and curl")


def require_netns() -> None:
    """A test that runs a command with no network needs an unprivileged network namespace."""
    probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False)
    need(probe.returncode == 0, "needs `unshare -rn` (an unprivileged network namespace)")


def guide_section(heading: str) -> str:
    """The text of one `##` section of the guide."""
    text = GUIDE.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## )", text, re.M | re.S)
    assert match, f"guide section {heading!r} not found"
    return match.group(1)


def guide_commands(heading: str) -> list[str]:
    """The shell lines of the fenced `sh` blocks under one `##` heading of the guide."""
    blocks = re.findall(r"```sh\n(.*?)```", guide_section(heading), re.S)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def guide_install_command(heading: str, version: str) -> str:
    """The one `install.sh` command of a section, with the placeholders filled in."""
    (command,) = [c for c in guide_commands(heading) if "install.sh" in c]
    return command.replace("<version>", version).replace("<target>", HOST)


def render_installer(ch: Channel, out: Path) -> None:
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


def stage_release_files(ch: Channel, version: str, where: Path) -> Path:
    """The five files the guide lists, for a version `ch.publish` already made, in a new `where`."""
    where.mkdir()
    bundle = f"decoy-{version}-{HOST}.tar.gz"
    render_installer(ch, where / "install.sh")
    for name in (bundle, f"{bundle}.sig"):
        shutil.copy(ch.tmp / name, where / name)
    signed = run_signer(
        "sshsig",
        "--in",
        str(where / bundle),
        "--out",
        str(where / f"{bundle}.sshsig"),
        key_file=ch.tmp / "release_key.pem",
    )
    assert signed.returncode == 0, signed.stderr
    digest = hashlib.sha256((where / bundle).read_bytes()).hexdigest()
    (where / f"{bundle}.sha256").write_text(f"{digest}  {bundle}\n")
    assert sorted(p.name for p in where.iterdir()) == sorted(
        ["install.sh", bundle, f"{bundle}.sig", f"{bundle}.sshsig", f"{bundle}.sha256"]
    )
    return where


def install_env(ch: Channel) -> dict[str, str]:
    """The disposable install home and the seams the fixture bundle's interpreter wrapper reads."""
    env = dict(
        os.environ,
        DECOY_HOME=str(ch.tmp / "home"),
        DECOY_BIN_DIR=str(ch.tmp / "bin"),
        **profile_isolation(ch.tmp),
        DECOY_NO_MODIFY_PATH="1",
        TEST_DECOY_SRC=str(Path(decoy.__file__).resolve().parent.parent),
        TEST_MAIN_PIN=str(ch.pins.main_file),
        TEST_BACKUP_PIN=str(ch.pins.backup_file),
    )
    for name in ("DECOY_LOCAL_BUNDLE", "DECOY_VERSION_URL", "DECOY_BUNDLE_BASE"):
        env.pop(name, None)
    # Every delete of the installer, the uninstaller and the guide's own commands goes through an
    # `rm` that acts only inside the test folder; their scratch folders are made there too.
    scratch = ch.tmp / "scratch"
    scratch.mkdir(exist_ok=True)
    env["TMPDIR"] = str(scratch)
    env["PATH"] = GuardedRm(ch.tmp / "guard", ch.tmp).path(env["PATH"])
    return env


def run_offline(command: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """One shell command in a network namespace with no interface."""
    return subprocess.run(
        ["unshare", "-rn", "sh", "-c", command],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def launcher_version(env: dict[str, str]) -> str:
    done = subprocess.run(
        [str(Path(env["DECOY_BIN_DIR"]) / "decoy"), "--version"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
