"""`install.sh` with unusual locations and with mirror URLs that hold a credential.

Every launcher check runs the installed launcher from another directory, because a launcher that
reads well can still name a path that only works where the installer ran. The download checks put a
marker in the user info and in the query of each URL and look for it in all output. They run
offline against a signed fixture release, on Linux and macOS.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.e2e.install._offline_release import install_env, stage_release_files
from tests.e2e.test_install_replace import HOST, Channel
from tests.unit.distribution._helpers import needs_ssh_keygen, run_signer

VERSION = "0.2.0"
MARKER = "CANARY-7d2f"
MIRROR = f"https://user:{MARKER}@mirror.invalid"

pytestmark = [
    pytest.mark.skipif(HOST is None, reason="this host is not a supported install target"),
    pytest.mark.skipif(not shutil.which("curl"), reason="needs curl"),
    needs_ssh_keygen,
]


def _serve_document(ch: Channel, files: Path) -> None:
    """Put the channel's current version document beside the release files, signed in both forms."""
    for name in ("version.json", "version.json.sig"):
        shutil.copy(ch.serve / name, files / name)
    document = str(files / "version.json")
    key_file = ch.tmp / "release_key.pem"
    signed = run_signer(
        "sshsig", "--in", document, "--out", f"{document}.sshsig", key_file=key_file
    )
    assert signed.returncode == 0, signed.stderr


@pytest.fixture
def release(tmp_path, release_pins):
    """A signed release: the files the guide lists, plus its signed version document."""
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version=VERSION)
    files = stage_release_files(ch, VERSION, tmp_path / "files")
    _serve_document(ch, files)
    return ch, files


def _sh(argv: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def _elsewhere(tmp_path: Path) -> Path:
    other = tmp_path / "elsewhere"
    other.mkdir(exist_ok=True)
    return other


# ------------------------------------------------------------------ locations
@pytest.mark.parametrize(
    ("home", "bin_dir"),
    [
        ("./runtime", "{root}/bin"),
        ("{root}/my home", "{root}/bin"),
        ("{root}/cost$HOME", "{root}/bin"),
        ("{root}/it's", "{root}/bin"),
        ('{root}/a"b`c\\d', "{root}/bin"),
        ("./it's $HOME", "./my bin"),
    ],
    ids=["relative", "space", "dollar", "single-quote", "other-specials", "relative-bin"],
)
def test_the_launcher_and_the_printed_recovery_command_run_from_another_directory(
    release, tmp_path, home, bin_dir
):
    ch, files = release
    root = tmp_path / "root"
    root.mkdir()
    env = install_env(ch) | {
        "DECOY_HOME": home.format(root=root),
        "DECOY_BIN_DIR": bin_dir.format(root=root),
        "DECOY_LOCAL_BUNDLE": str(files / f"decoy-{VERSION}-{HOST}.tar.gz"),
    }
    installer = ["sh", str(files / "install.sh")]

    done = _sh(installer, root, env)
    assert done.returncode == 0, done.stderr
    assert [p.name for p in (root / env["DECOY_HOME"] / "versions").iterdir()] == [VERSION]

    launcher = root / env["DECOY_BIN_DIR"] / "decoy"
    ran = _sh([str(launcher), "--version"], _elsewhere(tmp_path), env)
    assert (ran.returncode, ran.stdout.strip()) == (0, f"decoy {VERSION}"), ran.stderr

    refused = _sh(installer, root, env)
    assert refused.returncode != 0
    commands = re.findall(
        r"^decoy install: to (?:upgrade|repair), run: +(.*)$", refused.stderr, re.M
    )
    assert len(commands) == 2
    for command in commands:
        ran = _sh(["sh", "-c", command], _elsewhere(tmp_path), env)
        assert (ran.returncode, ran.stdout.strip()) == (0, f"decoy {VERSION}"), ran.stderr


def test_a_declared_version_that_is_not_a_folder_name_is_refused(tmp_path, release_pins):
    """`..` would name the install home, and a failed placement removes the folder it names."""
    ch = Channel(tmp_path, release_pins)
    ch.publish(release_pins.k1, version="..")
    files = stage_release_files(ch, "..", tmp_path / "files")
    ch.home.mkdir()
    (ch.home / "settings.json").write_text("{}")
    env = install_env(ch) | {"DECOY_LOCAL_BUNDLE": str(files / f"decoy-..-{HOST}.tar.gz")}

    done = _sh(["sh", str(files / "install.sh")], tmp_path, env)

    assert done.returncode == 1
    assert "invalid version string" in done.stderr
    assert (ch.home / "settings.json").read_text() == "{}"


# ------------------------------------------------------------------ credentials in download URLs
# A downloader that prints its URL on both streams, as a verbose one does. It serves the release
# files by the kind of URL it gets and fails for the kind named in $FAIL.
_LOUD = """\
#!/bin/sh
out=; url=
while [ $# -gt 0 ]; do
  case "$1" in -o|-O) out=$2; shift ;; -*) ;; *) url=$1 ;; esac
  shift
done
echo "GET $url"; echo "cannot get $url" >&2
echo "$url" >> "$URL_LOG"
case "$url" in *.sshsig) ext=.sshsig ;; *.sig) ext=.sig ;; *.sha256) ext=.sha256 ;; *) ext= ;; esac
case "$url" in *.tar.gz*) name=$BUNDLE; kind=bundle ;; *) name=version.json; kind=document ;; esac
case "$ext" in .sig|.sshsig) kind=$kind-signature ;; esac
[ "$kind" != "$FAIL" ] || exit 22
cp "$FILES/$name$ext" "$out"
"""
_TOOLS = (
    "sh uname tr cut head tail grep sed cat mktemp rm mkdir cp dirname tar gzip find openssl "
    "ssh-keygen base64 dd od wc date sha256sum shasum chmod ln cmp"
)


def _tool_path(folder: Path, downloader: str) -> str:
    """A PATH with the installer's tools and `downloader` as the only curl or wget."""
    folder.mkdir()
    for name in _TOOLS.split():
        if real := shutil.which(name):
            (folder / name).write_text(f'#!/bin/sh\nexec "{real}" "$@"\n')
    (folder / downloader).write_text(_LOUD)
    for tool in folder.iterdir():
        tool.chmod(0o755)
    return str(folder)


def _mirror_env(ch: Channel, files: Path, downloader: str, fail: str) -> dict[str, str]:
    return install_env(ch) | {
        "PATH": _tool_path(ch.tmp / "tools", downloader),
        "DECOY_VERSION_URL": f"{MIRROR}/version.json?token={MARKER}",
        "DECOY_BUNDLE_BASE": f"{MIRROR}/releases?token={MARKER}",
        "FILES": str(files),
        "BUNDLE": f"decoy-{VERSION}-{HOST}.tar.gz",
        "FAIL": fail,
        "URL_LOG": str(ch.tmp / "urls.log"),
    }


@pytest.mark.parametrize("downloader", ["curl", "wget"])
@pytest.mark.parametrize(
    ("fail", "says"),
    [
        ("document", "could not fetch version document"),
        ("document-signature", "could not fetch version-document signature"),
        ("bundle", "could not download bundle"),
        ("bundle-signature", "could not download bundle signature"),
    ],
)
def test_a_failed_download_is_named_without_its_url(release, tmp_path, downloader, fail, says):
    ch, files = release
    env = _mirror_env(ch, files, downloader, fail)

    done = _sh(["sh", str(files / "install.sh")], tmp_path, env)

    assert done.returncode == 1
    assert done.stderr.splitlines()[-1] == f"decoy install: {says} ({downloader} exit 22)"
    assert MARKER in Path(env["URL_LOG"]).read_text().splitlines()[-1]
    assert MARKER not in done.stdout + done.stderr
    assert "mirror.invalid" not in done.stdout + done.stderr


@pytest.mark.parametrize("latest", [VERSION, "0.3.0"], ids=["latest", "older"])
def test_a_successful_mirror_install_prints_no_url(release, tmp_path, latest):
    """An older version also fetches the `.sha256` file, the one download that may fail."""
    ch, files = release
    if latest != VERSION:
        ch.publish(ch.pins.k1, version=latest)
        _serve_document(ch, files)
    env = _mirror_env(ch, files, "curl", "none")

    done = _sh(["sh", str(files / "install.sh"), "--version", VERSION], tmp_path, env)

    assert done.returncode == 0, done.stderr
    assert f"installed decoy {VERSION}" in done.stderr
    assert (".sha256" in Path(env["URL_LOG"]).read_text()) == (latest != VERSION)
    assert MARKER not in done.stdout + done.stderr


class _NotFound(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_error(404)

    def log_message(self, *_args: object) -> None:
        pass


def test_a_verbose_curl_configuration_does_not_print_the_url(release, tmp_path):
    """The real curl, with `verbose` in the user's own .curlrc, prints the request line."""
    ch, files = release
    server = ThreadingHTTPServer(("127.0.0.1", 0), _NotFound)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://user:{MARKER}@127.0.0.1:{server.server_address[1]}/version.json?token={MARKER}"
    env = install_env(ch) | {"DECOY_VERSION_URL": url, "NO_PROXY": "127.0.0.1"}
    env.pop("CURL_HOME", None)
    (Path(env["HOME"]) / ".curlrc").write_text("verbose\n")
    try:
        control = _sh(["curl", "-LsSf", url, "-o", os.devnull], tmp_path, env)
        done = _sh(["sh", str(files / "install.sh")], tmp_path, env)
    finally:
        server.shutdown()
        server.server_close()

    assert MARKER in control.stderr, "the .curlrc is not read, so this test proves nothing"
    assert done.returncode == 1
    assert "could not fetch version document (curl exit 22)" in done.stderr
    assert MARKER not in done.stdout + done.stderr
