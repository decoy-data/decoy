"""AT-B1: the site files are the checked bytes and nothing else, and the pull request is fixed."""

from __future__ import annotations

import hashlib

import pytest
from packaging_tools import channel_document, sign_release
from packaging_tools.verified_install import StepFailed
from tests.conftest import public_pem
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._web_fixture import (
    BRANCH,
    CHANNEL,
    INSTALLER,
    TOKEN,
    make_release,
    make_web,
)

from decoy.distribution import signing


@pytest.fixture
def web(tmp_path, monkeypatch):
    return make_web(tmp_path, monkeypatch)


@pytest.fixture
def release(release_pins, tmp_path):
    return make_release(tmp_path, release_pins)


def _rel():
    return load_rel("_rel_web")


def _staged(web) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (web.checkout / "src" / "cli").iterdir()}


def _refused(call, code: str) -> None:
    with pytest.raises(StepFailed) as caught:
        call()
    assert caught.value.args == (code,)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_publish_stages_the_eight_files(web, release) -> None:
    record = _rel().stage_site_files(
        web.checkout,
        mode="publish",
        channel=release.channel,
        installer=release.dist,
        inventory=release.inventory,
    )
    wanted = {name: (release.dist / name).read_bytes() for name in INSTALLER}
    wanted |= dict(release.channel.files)
    assert _staged(web) == wanted
    digests = {f"src/cli/{n}": hashlib.sha256(data).hexdigest() for n, data in wanted.items()}
    assert (record.mode, record.files) == ("publish", digests)
    assert wanted["version.json"] != (release.dist / "version.json").read_bytes()


def test_a_resign_stages_the_four_document_files_only(web, release) -> None:
    _rel().stage_site_files(
        web.checkout,
        mode="resign",
        channel=release.channel,
        installer=None,
        inventory=release.inventory,
    )
    staged = _staged(web)
    assert set(staged) == {*CHANNEL, "install.sh"}
    assert staged["install.sh"] == b"old installer\n"
    assert {name: staged[name] for name in CHANNEL} == dict(release.channel.files)


@pytest.mark.parametrize(
    ("mode", "installer"),
    [("publish", False), ("resign", True), ("rollback", True), ("other", False)],
)
def test_only_a_publish_takes_an_installer(web, release, mode: str, installer: bool) -> None:
    """A publish without one would keep the old `install.sh`."""
    before = _staged(web)
    _refused(
        lambda: _rel().stage_site_files(
            web.checkout,
            mode=mode,
            channel=release.channel,
            installer=release.dist if installer else None,
            inventory=release.inventory,
        ),
        "web_files_mismatch",
    )
    assert _staged(web) == before


@pytest.mark.parametrize("name", INSTALLER)
def test_one_changed_installer_byte_stops_before_any_write(web, release, name: str) -> None:
    data = bytearray((release.dist / name).read_bytes())
    data[0] ^= 1
    (release.dist / name).write_bytes(bytes(data))
    before = _staged(web)
    _refused(
        lambda: _rel().stage_site_files(
            web.checkout,
            mode="publish",
            channel=release.channel,
            installer=release.dist,
            inventory=release.inventory,
        ),
        "web_files_mismatch",
    )
    assert _staged(web) == before


def test_a_staged_file_that_differs_by_one_byte_is_refused(web, release, monkeypatch) -> None:
    real = sign_release.write_atomic

    def damaging(out, data: bytes) -> None:
        real(out, data[:-1] + b"?" if str(out).endswith("version.json.sig") else data)

    monkeypatch.setattr(sign_release, "write_atomic", damaging)
    _refused(
        lambda: _rel().stage_site_files(
            web.checkout,
            mode="resign",
            channel=release.channel,
            installer=None,
            inventory=release.inventory,
        ),
        "web_files_mismatch",
    )


@pytest.mark.parametrize(
    "cell",
    [
        "ninth",
        "missing",
        "other-name",
        "no-installer-file",
        "not-a-checkout",
        "link-dir",
        "link-file",
    ],
)
def test_another_file_set_or_place_is_refused(web, release, tmp_path, cell: str) -> None:
    files = dict(release.channel.files)
    checkout, installer = web.checkout, release.dist
    if cell == "ninth":
        files["../../evil"] = b"x"
    elif cell == "missing":
        del files["version.json.sig"]
    elif cell == "other-name":
        files["install.ps1"] = files.pop("version.json.sig")
    elif cell == "no-installer-file":
        (release.dist / "install.sh.sshsig").unlink()
    elif cell == "not-a-checkout":
        checkout = tmp_path / "plain"
        checkout.mkdir()
    elif cell == "link-dir":
        outside = tmp_path / "outside"
        (web.checkout / "src" / "cli").rename(outside)
        (web.checkout / "src" / "cli").symlink_to(outside)
    elif cell == "link-file":
        (web.checkout / "src" / "cli" / "version.json").symlink_to(tmp_path / "elsewhere")
    _refused(
        lambda: _rel().stage_site_files(
            checkout,
            mode="publish",
            channel=channel_document.ChannelFiles(files),
            installer=installer,
            inventory=release.inventory,
        ),
        "web_files_mismatch",
    )
    assert not (tmp_path / "elsewhere").exists()


def test_the_pull_request_body_is_exact(web, release_pins) -> None:
    url = _rel().open_pull_request(BRANCH, version="1.0.0", serial=100, token=TOKEN)
    assert url == "https://github.com/decoy-data/decoy-web/pull/7"
    fingerprint = signing.fingerprint(public_pem(release_pins.k1))
    assert web.gh_calls() == [
        [
            "pr",
            "create",
            "--repo",
            "decoy-data/decoy-web",
            "--base",
            "main",
            "--head",
            BRANCH,
            "--title",
            "chore(cli): update the CLI site files for 1.0.0",
            "--body",
            f"Version: 1.0.0\nSerial: 100\nRelease key fingerprint: {fingerprint}",
        ]
    ]


@pytest.mark.parametrize(
    ("branch", "version", "serial", "code"),
    [
        ("main", "1.0.0", 100, "web_push_refused"),
        (BRANCH + "\n", "1.0.0", 100, "web_push_refused"),
        (BRANCH, "1.0.0\n", 100, "release_tool_refused"),
        (BRANCH, "1.0.0", True, "release_tool_refused"),
        (BRANCH, "1.0.0", 0, "release_tool_refused"),
    ],
    ids=["main", "branch-newline", "version-newline", "bool-serial", "zero-serial"],
)
def test_a_bad_pull_request_value_starts_no_gh(
    web, release_pins, branch, version, serial, code
) -> None:
    _refused(
        lambda: _rel().open_pull_request(branch, version=version, serial=serial, token=TOKEN), code
    )
    assert web.gh_calls() == []


def test_a_gh_answer_that_is_not_a_pull_request_is_refused(web, release_pins) -> None:
    web.fake_gh(url="https://example.invalid/pull/1")
    _refused(
        lambda: _rel().open_pull_request(BRANCH, version="1.0.0", serial=100, token=TOKEN),
        "release_tool_failed",
    )
