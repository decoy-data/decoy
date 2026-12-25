"""A decoy-web stand-in for the site commit tests: a local bare repository, a checkout of it, and
recording `git` and `gh` programs on PATH. Nothing here opens a connection to another host.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from packaging_tools import channel_document, release_inventory, release_net
from tests.unit.release._set_fixture import make_set

CHANNEL = ("version.json", "version.json.sig", "version.json.sshsig", "version.json.sha256")
INSTALLER = ("install.sh", "install.sh.sig", "install.sh.sshsig", "install.sh.sha256")
SITE = tuple(f"src/cli/{name}" for name in (*CHANNEL, *INSTALLER))
BRANCH = "release/cli-publish-4242-1"
TOKEN = "ghs_SENTINEL-web-token"
REAL_GIT = shutil.which("git") or "git"


def git(cwd: Path, *args: str) -> str:
    """Real git for the fixture itself, with no user configuration."""
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "seed",
        "GIT_AUTHOR_EMAIL": "seed@example.invalid",
        "GIT_COMMITTER_NAME": "seed",
        "GIT_COMMITTER_EMAIL": "seed@example.invalid",
    }
    return subprocess.run(
        [REAL_GIT, *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout


@dataclass
class Web:
    origin: Path
    checkout: Path
    bin: Path
    git_log: Path
    gh_log: Path

    def branches(self) -> set[str]:
        found = git(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        return set(found.split())

    def git_calls(self) -> list[dict]:
        if not self.git_log.exists():
            return []
        return [json.loads(line) for line in self.git_log.read_text().splitlines()]

    def gh_calls(self) -> list[list[str]]:
        if not self.gh_log.exists():
            return []
        return [json.loads(line) for line in self.gh_log.read_text().splitlines()]

    def program(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def fake_git(self, extra: str = "") -> None:
        """Real git, with each call's arguments and environment recorded. ``extra`` runs first."""
        self.program(
            "git",
            "import json, os, sys\n"
            f"with open({str(self.git_log)!r}, 'a') as log:\n"
            "    log.write(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ)}) + '\\n')\n"
            f"{extra}\n"
            f"os.execv({REAL_GIT!r}, [{REAL_GIT!r}, *sys.argv[1:]])",
        )

    def fake_gh(self, *, merged: str = "[]", url: str | None = None, code: int = 0) -> None:
        url = url or "https://github.com/decoy-data/decoy-web/pull/7"
        self.program(
            "gh",
            "import json, sys\n"
            f"with open({str(self.gh_log)!r}, 'a') as log:\n"
            "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"print({merged!r} if sys.argv[2] == 'list' else {url!r})\n"
            f"sys.exit({code})",
        )


def make_web(tmp_path: Path, monkeypatch) -> Web:
    """A bare `decoy-web` with one commit on `main`, and a checkout of it."""
    origin = tmp_path / "origin" / "decoy-data" / "decoy-web.git"
    origin.mkdir(parents=True)
    git(origin, "init", "-q", "--bare", "-b", "main")
    checkout = tmp_path / "web"
    git(tmp_path, "clone", "-q", str(origin), str(checkout))
    (checkout / "src" / "cli").mkdir(parents=True)
    (checkout / "README.md").write_text("site\n")
    (checkout / "src" / "cli" / "install.sh").write_text("old installer\n")
    git(checkout, "checkout", "-q", "-b", "main")
    git(checkout, "add", "-A")
    git(checkout, "commit", "-q", "-m", "seed")
    git(checkout, "push", "-q", "origin", "main")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(release_net, "DOWNLOAD_ORIGIN", (tmp_path / "origin").as_uri())
    web = Web(origin, checkout, bin_dir, tmp_path / "git.log", tmp_path / "gh.log")
    web.fake_git()
    web.fake_gh()
    return web


@dataclass
class Release:
    """A checked release set, its inventory and the channel files to serve."""

    dist: Path
    inventory: release_inventory.Inventory
    channel: channel_document.ChannelFiles


def make_release(tmp_path: Path, pins) -> Release:
    fx = make_set(tmp_path, pins)
    out = tmp_path / "inventory.json"
    digest = release_inventory.write_inventory(fx.dist, out)
    inventory = release_inventory.load_inventory(out, sha256=digest)
    # The served document is a later one than the sealed one in the set.
    served = {name: b"served " + name.encode() + b"\n" for name in CHANNEL}
    return Release(fx.dist, inventory, channel_document.ChannelFiles(served))
