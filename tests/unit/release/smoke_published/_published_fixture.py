"""A published release on a fixture host, for the published-smoke tests.

The release set is `_set_fixture.make_set` under the production artifact base, signed with the
throwaway keys of `release_pins`. `release_net` is replaced by a reader of that set, and `curl`
on `PATH` is a script that serves the same files for the production URLs, so the committed
`install.sh` runs for real and nothing leaves the machine. The set's bundles hold a shell
script as their interpreter, so the installer's own Python steps succeed and only a launcher
is written. The smoke steps that need an installed decoy are no-ops.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from packaging_tools import candidate as cand
from packaging_tools import (
    release_evidence,
    release_net,
    sign_release,
    smoke_candidate,
    smoke_install,
)
from packaging_tools.release_expectations import PriorChannel, SetIdentity, document_policy
from tests.unit.release import _set_fixture
from tests.unit.release._set_fixture import ENGINE_COMMIT, ENGINE_TAG, TARGETS, make_set
from tests.unit.release.pipeline._channel_fixture import write_channel

from decoy.distribution import release_identity
from decoy.distribution import version_document as vd
from decoy.distribution.targets import detect_target

VERSION = "1.0.0"
HOST = detect_target()
NOW = dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0)
# The steps after the install need an installed decoy.
LATER_STEPS = cand.SMOKE_STEPS[len(cand.INSTALL_STEPS) : -1]
needs_installer = pytest.mark.skipif(
    HOST is None or shutil.which("openssl") is None or shutil.which("curl") is None,
    reason="needs a supported host with openssl and curl",
)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=smoke", "-c", "user.email=smoke@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


@dataclass
class Published:
    fx: _set_fixture.SetFixture
    tmp: Path
    evidence: Path
    checkout: Path
    #: what `curl` serves for the production URLs
    mirror: Path
    #: what `asset_names` answers, or None for the files of the set
    names: set[str] | None = None
    downloads: list[str] = field(default_factory=list)
    installs: list[list[str]] = field(default_factory=list)

    @property
    def bundle(self) -> str:
        return self.fx.bundle(HOST or TARGETS[0])

    def argv(self, *extra: str) -> list[str]:
        return ["--from-published", "--evidence", str(self.evidence), "--target",
                HOST or TARGETS[0], *extra]  # fmt: skip

    def candidate_argv(self) -> list[str]:
        pubkey = self.tmp / "release.pub.pem"
        pubkey.write_bytes(self.fx.pins.main_file.read_bytes())
        return ["--from-dist", str(self.fx.dist), "--candidate",
                str(self.fx.path("candidate.json")), "--pubkey", str(pubkey),
                "--target", HOST or TARGETS[0]]  # fmt: skip

    def later_document(self, directory: Path, **edits: object) -> Path:
        """A later signed document over the same artifacts, with its three sidecars."""
        fields = {
            "serial": self.fx.serial + 1,
            "generated": NOW.strftime(vd.TIME_FORMAT),
            "expires": (NOW + dt.timedelta(days=30)).strftime(vd.TIME_FORMAT),
        } | edits
        data = vd.canonical_document_bytes(self.fx.document(**fields))
        return write_channel(directory, data, self.fx.key) / "version.json"

    def patch_installer(self, monkeypatch, old: str, new: str) -> None:
        """Edit the installer template and the set's `install.sh` alike, so the set still
        verifies and the installer that runs is the edited one."""
        template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
        assert old in template
        path = self.tmp / "template.sh"
        path.write_text(template.replace(old, new, 1), encoding="utf-8")
        monkeypatch.setattr(sign_release, "INSTALLER_TEMPLATE", path)
        pem = self.fx.pins.main_file.read_text(encoding="utf-8")
        self.fx.path("install.sh").write_text(
            sign_release.render_installer(path.read_text(encoding="utf-8"), pem), encoding="utf-8"
        )
        self.fx.refresh("primaries")
        self.approve()

    def approve(self) -> None:
        """Record the set's `candidate.json` as the approved one in the evidence."""
        shutil.copyfile(self.fx.path("candidate.json"), self.evidence / "candidate.json")


_INTERPRETER = r"""case "$*" in
  *"first_install --probe"*) ;;
  *decoy.distribution.first_install*)
    mkdir -p "$DECOY_BIN_DIR"
    printf '#!/bin/sh\necho decoy 1.0.0\n' > "$DECOY_BIN_DIR/decoy"
    chmod 755 "$DECOY_BIN_DIR/decoy" ;;
esac
"""


def _installs_a_launcher(stage: Path) -> None:
    """The bundle's interpreter stands in for `first_install`: it writes a launcher that
    answers `--version`."""
    script(stage / "python" / "bin" / "python3", _INTERPRETER)


def publish(tmp_path: Path, release_pins, monkeypatch, *, created: dt.datetime = NOW) -> Published:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    git(checkout, "init", "-q")
    git(checkout, "commit", "-q", "--allow-empty", "-m", "tagged")
    head = git(checkout, "rev-parse", "HEAD")
    monkeypatch.setattr(_set_fixture, "SHA", head)
    fx = make_set(tmp_path, release_pins, base=release_identity.ARTIFACT_BASE)
    policy = document_policy(created, PriorChannel.first_release())
    fx.serial, fx.generated = policy.serial, policy.generated
    for target in TARGETS:
        fx.make_bundle(target, mutate=_installs_a_launcher)
    fx.refresh("primaries")

    inputs = tmp_path / "inputs"
    release_evidence.write_sign_inputs(
        inputs, run_id=1, version=VERSION, created_at=created, live=None
    )
    build = {}
    for target in TARGETS:
        directory = tmp_path / f"evidence-{target}"
        directory.mkdir()
        (directory / "manifest.json").write_bytes(fx.manifests[target])
        (directory / "sbom.cdx.json").write_bytes(fx.sbom_bytes[target])
        build[target] = directory
    evidence = tmp_path / "evidence"
    release_evidence.write_evidence(
        evidence,
        sign_inputs=release_evidence.load_sign_inputs(inputs),
        build=build,
        candidate=fx.path("candidate.json"),
        identity=SetIdentity(head, ENGINE_TAG, ENGINE_COMMIT),
    )
    mirror = tmp_path / "mirror"
    shutil.copytree(fx.dist, mirror)
    return Published(fx, tmp_path, evidence, checkout, mirror)


def fake_curl(release: Published, directory: Path, *, on_loopback: str = "") -> Path:
    """A `curl` that serves the mirror for the production URLs and passes loopback URLs on."""
    real = shutil.which("curl")
    assert real is not None
    prefix = f"{release_identity.ARTIFACT_BASE}/v{VERSION}/"
    return script(
        directory / "curl",
        f'case "$2" in\n'
        f'  {shlex.quote(prefix)}*) name=${{2##*/}}; cp {shlex.quote(str(release.mirror))}/"$name"'
        f' "$4" 2>/dev/null && exit 0; exit 22 ;;\n'
        f'  http://127.0.0.1:*) {on_loopback}\n exec {shlex.quote(real)} "$@" ;;\n'
        f"esac\nexit 22\n",
    )


def stub_later_steps(monkeypatch) -> None:
    for step in LATER_STEPS:
        monkeypatch.setattr(smoke_candidate._Candidate, step, lambda self: None)


def record_installer_runs(release: Published, monkeypatch) -> None:
    real = subprocess.run

    def run(args, *rest, **kwargs):
        if list(args)[:1] == ["sh"]:
            release.installs.append([str(a) for a in args])
        return real(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture
def release(tmp_path, release_pins, monkeypatch) -> Published:
    return prepare(publish(tmp_path, release_pins, monkeypatch), monkeypatch)


def prepare(release: Published, monkeypatch) -> Published:
    """Put the fixture host in place of GitHub for ``release``."""
    from packaging_tools import smoke_published

    monkeypatch.setattr(smoke_published, "REPO_ROOT", release.checkout)
    prefix = f"{release_identity.ARTIFACT_BASE}/v{VERSION}/"

    def asset_names(version: str) -> frozenset[str]:
        assert version == VERSION
        found = release.names
        return (
            frozenset(p.name for p in release.fx.dist.iterdir())
            if found is None
            else frozenset(found)
        )

    def get(url: str, *, hosts: frozenset[str], limit: int, token: str | None = None):
        assert token is None and hosts == release_net.ASSET_HOSTS and url.startswith(prefix)
        release.downloads.append(url.removeprefix(prefix))
        path = release.fx.path(url.removeprefix(prefix))
        return path.read_bytes() if path.is_file() else None

    monkeypatch.setattr(release_net, "asset_names", asset_names)
    monkeypatch.setattr(release_net, "get", get)
    bin_dir = release.tmp / "host-bin"
    fake_curl(release, bin_dir)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE", raising=False)
    stub_later_steps(monkeypatch)
    record_installer_runs(release, monkeypatch)
    return release


def run_smoke(argv: list[str], capsys) -> tuple[int, dict | None, str]:
    rc = smoke_install.main(argv)
    out, err = capsys.readouterr()
    return rc, (json.loads(out) if out.strip() else None), err
