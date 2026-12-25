"""AT-M1: only the approved set, downloaded from the public release, reaches an installer."""

from __future__ import annotations

import hashlib

from packaging_tools import candidate as cand
from packaging_tools import release_net
from tests.unit.release._set_fixture import read_tar, write_tar
from tests.unit.release.smoke_published._published_fixture import (
    git,
    needs_installer,
    release,  # noqa: F401
    run_smoke,
)

pytestmark = needs_installer


def _refused(release, capsys, code: str) -> None:  # noqa: F811
    rc, summary, err = run_smoke(release.argv(), capsys)
    assert rc == 1
    assert summary["steps"] == {"published_set": "fail", "cleanup": "pass"}
    assert f"published_set: FAIL {code}" in err
    assert release.installs == []


def test_a_good_set_passes(release, capsys) -> None:  # noqa: F811
    rc, summary, err = run_smoke(release.argv(), capsys)
    assert rc == 0, err
    assert summary["steps"] == dict.fromkeys(cand.PUBLISHED_STEPS, "pass")
    assert sorted(release.downloads) == sorted(p.name for p in release.fx.dist.iterdir())
    assert len(release.downloads) == 36
    assert summary["source"] == "published"
    assert (
        summary["channel_sha256"]
        == hashlib.sha256(release.fx.path("version.json").read_bytes()).hexdigest()
    )
    record = cand.read_candidate(release.fx.path("candidate.json"))
    assert summary["sha256sums_sha256"] == record["sha256sums_sha256"]
    assert (summary["cli_version"], len(release.installs)) == ("1.0.0", 2)
    approved = release.fx.path("candidate.json").read_bytes()
    assert summary.get("candidate_sha256") == hashlib.sha256(approved).hexdigest()


def test_one_changed_bundle_with_rewritten_sums(release, capsys) -> None:  # noqa: F811
    fx = release.fx
    path = fx.path(release.bundle)
    old = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_bytes(path.read_bytes() + b"x")
    sums = fx.path("SHA256SUMS")
    sums.write_text(sums.read_text().replace(old, hashlib.sha256(path.read_bytes()).hexdigest()))
    _refused(release, capsys, "candidate_set_mismatch")


def test_a_substitute_set_signed_by_the_same_key(release, capsys) -> None:  # noqa: F811
    """Every signature and sum holds; only the bundle's content is not the approved one."""
    fx = release.fx
    target = next(t for t in fx.targets if fx.bundle(t) == release.bundle)
    fx.make_bundle(target, mutate=lambda stage: (stage / "payload.txt").write_bytes(b"other\n"))
    fx.refresh("primaries")
    _refused(release, capsys, "candidate_bundle_identity")


def test_a_repacked_set_that_verifies_is_not_the_approved_one(release, capsys) -> None:  # noqa: F811
    """The same stage packed again passes the set verifier. Only the approved candidate
    record tells it apart."""
    fx = release.fx
    path = fx.path(release.bundle)
    before = path.read_bytes()
    members = read_tar(path)
    for info, _ in members:
        info.mtime += 1
    write_tar(path, members)
    assert path.read_bytes() != before
    fx.refresh("primaries")
    _refused(release, capsys, "smoke_published_mismatch")


def test_a_missing_sidecar(release, capsys) -> None:  # noqa: F811
    release.fx.path(release.bundle + ".sshsig").unlink()
    _refused(release, capsys, "smoke_published_mismatch")


def test_a_listed_asset_that_cannot_be_downloaded(release, capsys) -> None:  # noqa: F811
    release.names = {p.name for p in release.fx.dist.iterdir()}
    release.fx.path(release.bundle + ".sshsig").unlink()
    _refused(release, capsys, "smoke_download_failed")


def test_a_37th_public_asset(release, capsys) -> None:  # noqa: F811
    release.names = {p.name for p in release.fx.dist.iterdir()} | {"install.ps1"}
    _refused(release, capsys, "smoke_published_mismatch")


def test_a_wrong_checkout(release, capsys) -> None:  # noqa: F811
    git(release.checkout, "commit", "-q", "--allow-empty", "-m", "later")
    _refused(release, capsys, "smoke_checkout_mismatch")


def test_damaged_evidence_is_refused_with_its_own_code(release, capsys) -> None:  # noqa: F811
    (release.evidence / "run.json").write_text("{}")
    _refused(release, capsys, "release_evidence_invalid")


def test_every_download_uses_the_tooling_asset_limit(release, capsys, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(release_net, "ASSET_LIMIT", 123_456_789)
    limits: set[int] = set()
    fake = release_net.get

    def get(url: str, **kwargs):
        limits.add(kwargs["limit"])
        return fake(url, **kwargs)

    monkeypatch.setattr(release_net, "get", get)
    assert run_smoke(release.argv(), capsys)[0] == 0
    assert limits == {123_456_789}
