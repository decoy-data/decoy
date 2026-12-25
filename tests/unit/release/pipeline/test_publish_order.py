"""AT-U1 and AT-U2: nothing is sealed before every file was read back, and only the approved bytes
are uploaded."""

from __future__ import annotations

import pytest
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._fake_host import FakeHost
from tests.unit.release.pipeline._publish_fixture import (
    UNLISTED,
    VERSION,
    Approved,
    PublicSite,
    RecordingHost,
    approved_fixture,  # noqa: F401  (fixture)
    flipped,
    refused,
)

BUNDLE = "decoy-1.0.0-linux-x86_64.tar.gz"


def _publish(
    approved: Approved,
    host: RecordingHost,
    site: PublicSite,
    version: str = VERSION,
    before_write=None,
):
    load_rel("_rel_publish").publish_set(
        host,
        directory=approved.fx.dist,
        inventory=approved.inventory,
        version=version,
        before_write=before_write or (lambda: host.calls.append(("guard", ""))),
        get=site.get,
        sleep=site.sleep,
    )


@pytest.fixture
def run(approved):
    host = RecordingHost()
    return approved, host, PublicSite(host)


def _expected(names: list[str], uploads: list[str]) -> list[tuple[str, str]]:
    return (
        [("list", ""), ("guard", "")]
        + [("put", name) for name in uploads]
        + [("list", "")]
        + [("origin", name) for name in names]
        + [("list", ""), ("guard", ""), ("seal", "")]
        + [("get", name) for name in names]
    )


@pytest.mark.parametrize("held", [0, 1, 20, 36], ids=["empty", "one", "partial", "full-draft"])
def test_a_draft_is_completed_read_back_sealed_and_read(run, held: int) -> None:
    approved, host, site = run
    names = sorted(approved.inventory.files)
    host.hold(approved, names[:held])
    _publish(approved, host, site)
    assert len(names) == 36
    assert host.calls == _expected(names, names[held:])
    assert host.sealed(VERSION)
    assert site.slept == []


def test_a_sealed_release_with_the_exact_set_is_only_read(run) -> None:
    approved, host, site = run
    names = sorted(approved.inventory.files)
    host.hold(approved, names, seal=True)
    _publish(approved, host, site)
    assert host.calls == [("list", "")] + [("get", name) for name in names]


@pytest.mark.parametrize("cell", ["one-short", "empty", "other-bytes", "extra"])
@pytest.mark.parametrize("sealed", [True, False], ids=["sealed", "draft"])
def test_another_release_on_the_host_stops(run, tmp_path, cell: str, sealed: bool) -> None:
    approved, host, site = run
    names = sorted(approved.inventory.files)
    other = tmp_path / "other"
    other.write_bytes(b"other bytes")
    if cell == "one-short":
        host.hold(approved, names[1:])
    elif cell == "other-bytes":
        host.hold(approved, names[1:])
        host.put_new(VERSION, names[0], other)
    elif cell == "extra":
        host.hold(approved, names)
        host.put_new(VERSION, "install.ps1", other)
    if sealed:
        host.seal(VERSION)
    elif cell in ("one-short", "empty"):
        return  # a partial draft is completed, covered above
    host.calls.clear()
    refused("publish_release_conflict", lambda: _publish(approved, host, site))
    assert host.calls == [("list", "")]


@pytest.mark.parametrize("name", [BUNDLE, "SHA256SUMS"])
def test_a_lost_upload_stops_before_the_seal_and_a_rerun_completes(run, name: str) -> None:
    approved, host, site = run
    host.lost = {name}
    refused("publish_asset_unavailable", lambda: _publish(approved, host, site))
    assert host.steps("seal") == [] and site.urls == []
    host.lost = set()
    host.calls.clear()
    _publish(approved, host, site)
    assert host.steps("put") == [name]
    assert host.steps("seal") == [""]


@pytest.mark.parametrize("name", [BUNDLE, "install.sh", *UNLISTED])
@pytest.mark.parametrize("change", ["flip", "missing"])
def test_a_file_changed_between_jobs_reaches_no_host(run, name: str, change: str) -> None:
    approved, host, site = run
    path = approved.fx.path(name)
    if change == "flip":
        path.write_bytes(flipped(path.read_bytes()))
    else:
        path.unlink()
    refused("release_inventory_mismatch", lambda: _publish(approved, host, site))
    assert host.calls == [] and site.urls == []


@pytest.mark.parametrize("name", [BUNDLE, *UNLISTED])
def test_one_byte_changed_at_the_origin_stops_before_the_seal(run, name: str) -> None:
    approved, host, site = run
    host.damaged = {name}
    refused("publish_digest_mismatch", lambda: _publish(approved, host, site))
    assert host.steps("seal") == [] and site.urls == []


@pytest.mark.parametrize("name", [BUNDLE, "candidate.json.sig"])
def test_one_byte_changed_in_public_stops_at_once(run, name: str) -> None:
    approved, host, site = run
    site.damaged = {name}
    refused("publish_digest_mismatch", lambda: _publish(approved, host, site))
    assert [url.rsplit("/", 1)[1] for url in site.urls].count(name) == 1
    assert site.urls[-1].endswith("/" + name)
    assert site.slept == []


@pytest.mark.parametrize("fails_at", [1, 2], ids=["before-the-first-write", "before-the-seal"])
def test_a_guard_that_refuses_stops_the_next_write(run, fails_at: int) -> None:
    approved, host, site = run
    asked: list[int] = []

    def guard() -> None:
        asked.append(1)
        if len(asked) == fails_at:
            raise StepFailed("publish_version_refused")

    refused("publish_version_refused", lambda: _publish(approved, host, site, before_write=guard))
    assert host.steps("seal") == [] and site.urls == []
    assert len(host.steps("put")) == (0 if fails_at == 1 else 36)


def _largest(approved: Approved) -> int:
    return max(approved.fx.path(name).stat().st_size for name in approved.inventory.files)


def test_a_file_the_public_read_cannot_take_reaches_no_host(run, monkeypatch) -> None:
    """A release sealed with such a file could never pass the public check."""
    approved, host, site = run
    monkeypatch.setattr(release_net, "ASSET_LIMIT", _largest(approved) - 1)
    refused("publish_asset_oversize", lambda: _publish(approved, host, site))
    assert host.calls == [] and site.urls == []


@pytest.mark.parametrize(
    ("change", "code"),
    [("extra", "publish_release_conflict"), ("gone", "publish_asset_unavailable")],
)
def test_a_draft_that_changes_during_the_read_back_is_not_sealed(
    run, tmp_path, monkeypatch, change: str, code: str
) -> None:
    approved, host, site = run
    last = sorted(approved.inventory.files)[-1]
    other = tmp_path / "other"
    other.write_bytes(b"other bytes")
    read = host.read_origin

    def read_origin(version: str, name: str) -> bytes:
        data = read(version, name)
        if name == last and change == "extra":
            FakeHost.put_new(host, version, "install.ps1", other)
        elif name == last:
            del host._files[version][name]
        return data

    monkeypatch.setattr(host, "read_origin", read_origin)
    refused(code, lambda: _publish(approved, host, site))
    assert host.steps("seal") == [] and site.urls == []


def test_a_file_of_exactly_the_limit_is_published(run, monkeypatch) -> None:
    approved, host, site = run
    monkeypatch.setattr(release_net, "ASSET_LIMIT", _largest(approved))
    _publish(approved, host, site)
    assert host.sealed(VERSION)


@pytest.mark.parametrize("version", ["1.0.1", "1.0.0rc1", "v1.0.0", "1.0.0\n", ""])
def test_the_inventory_of_another_version_reaches_no_host(run, version: str) -> None:
    approved, host, site = run
    refused("publish_digest_mismatch", lambda: _publish(approved, host, site, version=version))
    assert host.calls == [] and site.urls == []
