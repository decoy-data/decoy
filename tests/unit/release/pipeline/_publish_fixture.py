"""A release set with its loaded inventory, a recording host and a fake public download.

The public fake serves a sealed release only, as GitHub does, and writes each read into the host's
call log, so one list shows the order of every step.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from packaging_tools import release_inventory, release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._set_fixture import SetFixture, make_set
from tests.unit.release.pipeline._fake_host import FakeHost

from decoy.distribution import release_identity

VERSION = "1.0.0"
UNLISTED = ("SHA256SUMS", "candidate.json", "candidate.json.sig", "candidate.json.sshsig")


@dataclass
class Approved:
    fx: SetFixture
    path: Path
    digest: str
    inventory: release_inventory.Inventory


@pytest.fixture(name="approved")
def approved_fixture(release_pins, tmp_path) -> Approved:
    fx = make_set(tmp_path, release_pins)
    path = tmp_path / "inventory.json"
    digest = release_inventory.write_inventory(fx.dist, path)
    return Approved(fx, path, digest, release_inventory.load_inventory(path, sha256=digest))


class RecordingHost(FakeHost):
    """`calls` holds (step, name). `lost` uploads report success and keep nothing. `damaged`
    names come back from the origin with one byte changed."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []
        self.lost: set[str] = set()
        self.damaged: set[str] = set()

    def list(self, version: str) -> dict[str, str]:
        self.calls.append(("list", ""))
        return super().list(version)

    def put_new(self, version: str, name: str, path: Path) -> None:
        self.calls.append(("put", name))
        if name not in self.lost:
            super().put_new(version, name, path)

    def read_origin(self, version: str, name: str) -> bytes:
        self.calls.append(("origin", name))
        data = super().read_origin(version, name)
        return flipped(data) if name in self.damaged else data

    def seal(self, version: str) -> None:
        self.calls.append(("seal", ""))
        super().seal(version)

    def hold(self, approved: Approved, names, *, seal: bool = False) -> None:
        """Put files on the host before the run, outside the call log."""
        for name in names:
            FakeHost.put_new(self, VERSION, name, approved.fx.path(name))
        if seal:
            FakeHost.seal(self, VERSION)

    def steps(self, step: str) -> list[str]:
        return [name for kind, name in self.calls if kind == step]


def flipped(data: bytes) -> bytes:
    return data[:-1] + bytes([data[-1] ^ 1])


class PublicSite:
    """The `get` of the publish steps. `script[name]` is consumed first, one answer per read:
    None is a 404, "fail" a failed read, bytes a body."""

    def __init__(self, host: RecordingHost, version: str = VERSION) -> None:
        self.host = host
        self.version = version
        self.script: dict[str, list[object]] = {}
        self.damaged: set[str] = set()
        self.urls: list[str] = []
        self.hosts: set[frozenset[str]] = set()
        self.tokens: set[object] = set()
        self.slept: list[float] = []

    def get(self, url: str, *, hosts: frozenset[str], limit: int, token: str | None = None):
        name = url.rsplit("/", 1)[1]
        assert url == release_identity.artifact_url(self.version, name)
        assert limit == release_net.ASSET_LIMIT
        self.urls.append(url)
        self.hosts.add(hosts)
        self.tokens.add(token)
        self.host.calls.append(("get", name))
        if self.script.get(name):
            answer = self.script[name].pop(0)
            if answer == "fail":
                raise StepFailed("release_fetch_failed")
            return answer
        if not FakeHost.sealed(self.host, self.version):
            return None
        data = FakeHost.read_origin(self.host, self.version, name)
        return flipped(data) if name in self.damaged else data

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


def refused(code: str, call) -> None:
    with pytest.raises((StepFailed, ValueError)) as caught:
        call()
    assert str(caught.value) == code
    assert caught.value.__cause__ is None and caught.value.__context__ is None
