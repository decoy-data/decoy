"""AT-M2: the online install downloads what it installs, and nothing else."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from packaging_tools import candidate as cand
from packaging_tools import sign_release, smoke_published
from tests.unit.release.smoke_published._published_fixture import (
    needs_installer,
    release,  # noqa: F401
    run_smoke,
    script,
)

from decoy.distribution import release_identity

BUNDLE = "decoy-1.0.0-linux-x86_64.tar.gz"
BASE = {"version.json", "version.json.sig", BUNDLE}


def _online_failed(release, capsys, *extra: str) -> str:  # noqa: F811
    rc, summary, err = run_smoke(release.argv(*extra), capsys)
    assert rc == 1, err
    assert summary["steps"]["install"] == "pass"
    assert summary["steps"]["online_install"] == "fail"
    assert "online_install: FAIL smoke_online_install_failed" in err
    return err


def _used(release, capsys) -> set[str]:  # noqa: F811
    """A green run, with the names the online installer asked for."""
    seen: list[set[str]] = []
    real = smoke_published.downloads_expected

    def spy(names: set[str], bundle: str) -> bool:
        seen.append(set(names))
        return real(names, bundle)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(smoke_published, "downloads_expected", spy)
        rc, summary, err = run_smoke(release.argv(), capsys)
    assert rc == 0, err
    assert summary["steps"] == dict.fromkeys(cand.PUBLISHED_STEPS, "pass")
    assert len(seen) == 1
    return seen[0]


@needs_installer
def test_the_hosts_own_signature_route(release, capsys) -> None:  # noqa: F811
    name = release.bundle
    base = {"version.json", "version.json.sig", name}
    assert _used(release, capsys) in (
        base | {name + ".sig"},
        base | {"version.json.sshsig", name + ".sshsig"},
    )


@needs_installer
def test_the_sshsig_route(release, capsys, monkeypatch) -> None:  # noqa: F811
    if shutil.which("ssh-keygen") is None:
        pytest.skip("needs ssh-keygen")
    # No openssl passes the known answer, so the installer takes ssh-keygen.
    broken = release.tmp / "no-openssl"
    for tool in ("openssl", "openssl3"):
        script(broken / tool, "exit 1\n")
    monkeypatch.setenv("PATH", f"{broken}{os.pathsep}{os.environ['PATH']}")
    line = next(
        ln
        for ln in sign_release.INSTALLER_TEMPLATE.read_text("utf-8").splitlines()
        if ln.startswith("OPENSSL_FALLBACKS=")
    )
    release.patch_installer(monkeypatch, line, 'OPENSSL_FALLBACKS=""')
    name = release.bundle
    assert _used(release, capsys) == {
        "version.json",
        "version.json.sig",
        "version.json.sshsig",
        name,
        name + ".sshsig",
    }


@needs_installer
def test_a_failed_bundle_fetch_has_no_local_copy_to_fall_back_on(release, capsys) -> None:  # noqa: F811
    (release.mirror / release.bundle).unlink()
    _online_failed(release, capsys)


@needs_installer
def test_an_extra_fetch_by_the_online_installer_fails(release, capsys, monkeypatch) -> None:  # noqa: F811
    old = '  VDOC_SIG="$WORK/vdoc.sig"\n'
    new = old + "  curl -LsSf https://example.invalid/extra -o /dev/null 2>/dev/null || true\n"
    release.patch_installer(monkeypatch, old, new)
    _online_failed(release, capsys)


@needs_installer
def test_an_online_install_that_lays_nothing_down_fails(release, capsys, monkeypatch) -> None:  # noqa: F811
    # Every expected download happens, then the online installer exits 0 without installing.
    old = "# 3) quarantine-extract"
    release.patch_installer(monkeypatch, old, '[ -z "${DECOY_LOCAL_BUNDLE:-}" ] && exit 0\n' + old)
    _online_failed(release, capsys)


@needs_installer
def test_the_installer_gets_no_curl_configuration_of_the_caller(
    release,  # noqa: F811
    capsys,
    monkeypatch,
) -> None:
    monkeypatch.setenv("CURL_HOME", str(release.tmp))
    old = "need mktemp\n"
    new = old + '[ -z "${CURL_HOME:-}" ] || die "curl configuration"\n'
    release.patch_installer(monkeypatch, old, new)
    rc, _, err = run_smoke(release.argv(), capsys)
    assert rc == 0, err


@needs_installer
def test_any_fetch_by_the_offline_installer_fails(release, capsys, monkeypatch) -> None:  # noqa: F811
    old = "need mktemp\n"
    new = old + "curl -LsSf https://example.invalid/extra -o /dev/null 2>/dev/null || true\n"
    release.patch_installer(monkeypatch, old, new)
    rc, summary, err = run_smoke(release.argv(), capsys)
    assert (rc, summary["steps"]["install"]) == (1, "fail"), err
    assert "install: FAIL smoke_install_failed" in err


@needs_installer
def test_a_later_document_with_a_wrong_digest_is_refused(release, capsys) -> None:  # noqa: F811
    document = release.later_document(release.tmp / "later")
    (document.parent / "version.json.sha256").write_text("0" * 64 + "  version.json\n")
    rc, summary, err = run_smoke(release.argv("--version-doc", str(document)), capsys)
    assert (rc, summary["steps"]) == (
        1,
        {"published_set": "pass", "channel_document": "fail", "cleanup": "pass"},
    )
    assert "channel_document: FAIL channel_document_mismatch" in err
    assert release.installs == []


@pytest.mark.parametrize(
    "seen",
    [
        BASE | {BUNDLE + ".sig"},
        BASE | {"version.json.sshsig", BUNDLE + ".sshsig"},
    ],
    ids=["openssl", "sshsig"],
)
def test_the_two_accepted_download_sets(seen: set[str]) -> None:
    assert smoke_published.downloads_expected(seen, BUNDLE)


@pytest.mark.parametrize(
    "seen",
    [
        BASE | {BUNDLE + ".sshsig"},
        BASE | {BUNDLE + ".sig", "version.json.sshsig"},
        BASE | {BUNDLE + ".sig", "other"},
        BASE,
        {"version.json", BUNDLE, BUNDLE + ".sig"},
        {"version.json", "version.json.sig", BUNDLE + ".sig"},
        set(),
    ],
    ids=[
        "no-document-sshsig",
        "mixed-routes",
        "other",
        "no-bundle-sig",
        "no-document-sig",
        "no-bundle",
        "nothing",
    ],
)
def test_any_other_download_set_is_refused(seen: set[str]) -> None:
    assert not smoke_published.downloads_expected(seen, BUNDLE)


def test_the_recording_curl_names_only_the_exact_urls(tmp_path: Path) -> None:
    real = script(tmp_path / "real-curl", "exit 0\n")
    asset = release_identity.artifact_url("1.0.0", BUNDLE)
    expected = {asset: BUNDLE, asset + ".sig": BUNDLE + ".sig"}
    record = tmp_path / "record"
    shim = tmp_path / "curl"
    shim.write_text(smoke_published.recorder_script(str(real), expected, record))
    shim.chmod(0o755)
    refused = [
        asset.replace("decoy-data/decoy/", "someone/decoy/"),
        asset.replace("/v1.0.0/", "/v1.0.1/"),
        asset.replace("x86_64", "aarch64"),
        asset + ".sshsig",
        asset.replace("https://", "https://user:secret@"),
        asset + "?x=1",
        asset + "x",
        "*",
    ]
    calls = [["-LsSf", url, "-o", "f"] for url in [asset, asset + ".sig", *refused]]
    calls += [["-LsSfk", asset, "-o", "f"], ["-LsSf", asset, "-o", "f", "https://x.invalid"]]
    for args in calls:
        assert subprocess.run([str(shim), *args], cwd=tmp_path).returncode == 0
    assert record.read_text().splitlines() == [BUNDLE, BUNDLE + ".sig"] + ["other"] * 10
