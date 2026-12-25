"""AT-U3: the public byte check, its retries, its redirect hosts and the `check-published` command."""

from __future__ import annotations

import pytest
from packaging_tools import release_net
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._stage_fixture import ROOT
from tests.unit.release.pipeline._publish_fixture import (
    VERSION,
    Approved,
    PublicSite,
    RecordingHost,
    approved_fixture,  # noqa: F401  (fixture)
    refused,
)
from tests.unit.release.pipeline.test_net import _tls, server  # noqa: F401  (fixtures)

from decoy.distribution import release_identity

FIRST = "SHA256SUMS"  # sorts before every other name of a set


@pytest.fixture
def site(approved) -> PublicSite:
    host = RecordingHost()
    host.hold(approved, approved.inventory.files, seal=True)
    return PublicSite(host)


def _check(approved: Approved, get, sleep, version: str = VERSION) -> None:
    load_rel("_rel_publish").check_public(approved.inventory, version=version, get=get, sleep=sleep)


def test_every_file_is_read_from_its_public_url(approved, site) -> None:
    _check(approved, site.get, site.sleep)
    assert site.urls == [
        release_identity.artifact_url(VERSION, name) for name in sorted(approved.inventory.files)
    ]
    assert len(site.urls) == 36
    assert site.hosts == {release_net.ASSET_HOSTS}
    assert site.tokens == {None}
    assert site.slept == []


@pytest.mark.parametrize(
    "answers",
    [[None, None], ["fail", None], [None] * 6, ["fail"] * 6],
    ids=["404-twice", "failed-then-404", "six-404", "six-failed"],
)
def test_a_404_or_a_failed_read_is_retried(approved, site, answers) -> None:
    site.script = {FIRST: list(answers)}
    _check(approved, site.get, site.sleep)
    assert site.slept == [20.0] * len(answers)
    assert len(site.urls) == 36 + len(answers)


@pytest.mark.parametrize("answer", [None, "fail"], ids=["404", "failed"])
def test_seven_failures_are_refused(approved, site, answer) -> None:
    site.script = {FIRST: [answer] * 7}
    refused("publish_asset_unavailable", lambda: _check(approved, site.get, site.sleep))
    assert site.slept == [20.0] * 6
    assert len(site.urls) == 7


def test_wrong_bytes_are_not_retried(approved, site) -> None:
    site.script = {FIRST: [b"other"]}
    refused("publish_digest_mismatch", lambda: _check(approved, site.get, site.sleep))
    assert len(site.urls) == 1 and site.slept == []


def test_an_empty_body_is_wrong_bytes_and_not_a_404(approved, site) -> None:
    site.script = {FIRST: [b""]}
    refused("publish_digest_mismatch", lambda: _check(approved, site.get, site.sleep))
    assert len(site.urls) == 1


def test_a_redirect_to_another_host_is_never_followed(approved, request) -> None:
    """The real reader against a local server: the download answers with a redirect to a host that
    is not one of GitHub's asset hosts."""
    net_server = request.getfixturevalue("server")
    net_server.routes["/f"] = [(302, {"Location": net_server.url("/g", "localhost")}, b"")]
    net_server.routes["/g"] = [(200, {}, approved.fx.path(FIRST).read_bytes())]

    def get(url: str, **kwargs):
        return release_net.get(net_server.url("/f"), **kwargs)

    slept: list[float] = []
    refused("publish_asset_unavailable", lambda: _check(approved, get, slept.append))
    assert [path for path, _ in net_server.seen] == ["/f"] * 7
    assert len(slept) == 6


def test_another_version_is_refused_before_any_read(approved, site) -> None:
    refused(
        "publish_digest_mismatch",
        lambda: _check(approved, site.get, site.sleep, version="1.0.1"),
    )
    assert site.urls == []


def test_both_readers_of_a_public_asset_are_one(monkeypatch) -> None:
    """`_rel_publish` and the published smoke read through `release_net.public_asset`."""
    seen = []
    monkeypatch.setattr(release_net, "get", lambda url, **kwargs: seen.append((url, kwargs)))
    assert release_net.public_asset(VERSION, "install.sh") is None
    url = release_identity.artifact_url(VERSION, "install.sh")
    assert seen == [(url, {"hosts": release_net.ASSET_HOSTS, "limit": release_net.ASSET_LIMIT})]
    for path in ("scripts/release/_rel_publish.py", "packaging_tools/smoke_published.py"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "release_net.public_asset(" in text and "ASSET_HOSTS" not in text, path


def _command(monkeypatch, approved: Approved, site: PublicSite, **changes: str) -> int:
    monkeypatch.setattr(release_net, "get", site.get)
    monkeypatch.setattr("time.sleep", site.sleep)
    options = {
        "--version": VERSION,
        "--inventory": str(approved.path),
        "--inventory-sha256": approved.digest,
    } | {f"--{key.replace('_', '-')}": value for key, value in changes.items()}
    argv = ["check-published", *[part for pair in options.items() for part in pair]]
    return load_rel("release_pipeline").main(argv)


def test_the_command_checks_the_public_files(monkeypatch, capsys, approved, site) -> None:
    assert _command(monkeypatch, approved, site) == 0
    assert len(site.urls) == 36
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"inventory_sha256": "0" * 64}, "release_inventory_mismatch"),
        ({"version": "1.0.1"}, "publish_digest_mismatch"),
        ({"channel": "/none"}, "release_evidence_invalid"),
        ({"channel_sha256": "0" * 64}, "release_evidence_invalid"),
        ({"channel_sha256": ""}, "release_evidence_invalid"),
        ({"inputs_sha256": ""}, "release_evidence_invalid"),
    ],
    ids=[
        "another-digest",
        "another-version",
        "unused-channel",
        "unused-digest",
        "empty-channel-digest",
        "empty-inputs-digest",
    ],
)
def test_the_command_refuses_before_any_read(
    monkeypatch, capsys, approved, site, changes, code
) -> None:
    assert _command(monkeypatch, approved, site, **changes) == 1
    assert capsys.readouterr().err.splitlines() == [f"release_pipeline: {code}"]
    assert site.urls == []


def test_the_command_reports_a_missing_file(monkeypatch, capsys, approved, site) -> None:
    site.script = {FIRST: [None] * 7}
    assert _command(monkeypatch, approved, site) == 1
    assert capsys.readouterr().err.splitlines() == ["release_pipeline: publish_asset_unavailable"]


@pytest.mark.parametrize("option", ["--version", "--inventory", "--inventory-sha256"])
def test_every_option_is_required(option: str, capsys) -> None:
    options = {"--version": "1.0.0", "--inventory": "x", "--inventory-sha256": "0" * 64}
    del options[option]
    argv = ["check-published", *[part for pair in options.items() for part in pair]]
    assert load_rel("release_pipeline").main(argv) == 2
    assert "usage" in capsys.readouterr().err
