"""AT-M5: no text of an installer's child reaches a stream, a summary, a row or a file."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from packaging_tools import smoke_candidate, smoke_install
from packaging_tools._verified_install import StepFailed
from tests.unit.release.smoke_published._published_fixture import (
    needs_installer,
    release,  # noqa: F401
    script,
)

SENTINEL = "https://user:CREDENTIAL-SENTINEL@example.invalid/x"


def _failing_tar(release, monkeypatch, when: str) -> None:  # noqa: F811
    """A `tar` that writes the sentinel to both streams and fails, when ``when`` holds."""
    real = shutil.which("tar")
    assert real is not None
    directory = release.tmp / "bad-tar"
    script(
        directory / "tar",
        f"if {when}; then echo {SENTINEL}; echo {SENTINEL} >&2; exit 1; fi\n"
        f'exec {shlex.quote(real)} "$@"\n',
    )
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")


def _silent(release, capsys, argv: list[str]) -> dict:  # noqa: F811
    rc = smoke_install.main(argv)
    out, err = capsys.readouterr()
    assert rc == 1, err
    assert "CREDENTIAL-SENTINEL" not in out + err
    assert "installer: exit status 1" in err
    for path in release.tmp.rglob("*"):
        if path.is_file() and path.parent.name != "bad-tar":
            assert b"CREDENTIAL-SENTINEL" not in path.read_bytes(), path
    return json.loads(out)


@needs_installer
@pytest.mark.parametrize("mode", ["published", "local"])
def test_the_offline_install(release, capsys, monkeypatch, mode: str) -> None:  # noqa: F811
    _failing_tar(release, monkeypatch, "true")
    argv = release.argv() if mode == "published" else release.candidate_argv()
    summary = _silent(release, capsys, argv)
    assert summary["steps"]["install"] == "fail"


@needs_installer
def test_the_online_install(release, capsys, monkeypatch) -> None:  # noqa: F811
    _failing_tar(release, monkeypatch, '[ -n "${DECOY_VERSION_URL:-}" ]')
    summary = _silent(release, capsys, release.argv())
    assert summary["steps"]["install"] == "pass"
    assert summary["steps"]["online_install"] == "fail"


def _build_smoke_stubs(monkeypatch, work: Path) -> None:
    """Stand-ins for the build steps of the synthetic smoke, which need a real CPython. The
    installer and the launcher are real children that write the sentinel and fail."""
    said = f"echo {SENTINEL}; echo {SENTINEL} >&2; exit 1\n"

    def source(root: Path) -> Path:
        (root / "source" / "examples").mkdir(parents=True)
        (root / "source" / "examples" / "generate_example.yaml").write_text("x: 1\n")
        return root / "source"

    def bundle(python_archive, wheels, out: Path, version: str, key, source) -> None:
        out.mkdir()
        name = f"decoy-{version}-linux-x86_64.tar.gz"
        (out / name).write_bytes(bytes(5_000_002))
        (out / f"{name}.sig").write_text("sig\n")

    def install(install_sh, *, home, bindir: Path, version_url, pub, extra_env=None):
        script(bindir / "decoy", said)
        return subprocess.run(["sh", "-c", said], capture_output=True, text=True)

    monkeypatch.setattr(smoke_install, "_stage_source", source)
    monkeypatch.setattr(smoke_install, "_stage_wheels", lambda wheels, root: root)
    monkeypatch.setattr(smoke_install, "_build_cli_wheel", lambda *a: None)
    monkeypatch.setattr(smoke_install, "_run_build_bundle", bundle)
    monkeypatch.setattr(smoke_install, "_make_version_doc", lambda *a: None)
    monkeypatch.setattr(smoke_install, "_make_no_native_bundle", lambda root, dist, key: dist)
    monkeypatch.setattr(smoke_install, "_install", install)
    monkeypatch.setattr(tempfile, "tempdir", str(work))


def test_the_build_smoke_prints_no_child_output(tmp_path, capsys, monkeypatch) -> None:
    work = tmp_path / "work"
    work.mkdir()
    _build_smoke_stubs(monkeypatch, work)
    argv = ["--python-archive", str(tmp_path / "a"), "--wheels", str(tmp_path / "w")]
    assert smoke_install.main(argv) == 1
    out, err = capsys.readouterr()
    assert "[FAIL] case1.install -- exit status 1" in out
    assert "[FAIL] case1.dp_fit -- smoke_dp_fit_failed" in out
    assert "case5.upgrade" in out
    assert "CREDENTIAL-SENTINEL" not in out + err


def test_the_engine_probe_keeps_only_a_version(monkeypatch) -> None:
    """The summary repeats the engine version, so other output of that child must not pass."""
    pem = "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n"
    said = f"warning: {SENTINEL}\n0.27.0\n"
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: pem if "release_key" in code else said,
    )
    run = smoke_candidate._Candidate.__new__(smoke_candidate._Candidate)
    run.pub_pem, run.engine_version = pem, ""
    run.record = {"engine_tag": "v0.27.0"}
    with pytest.raises(StepFailed) as caught:
        run.bundle_key()
    assert (caught.value.code, run.engine_version) == ("smoke_engine_version", "")
    said = "7.8.9\n"
    with pytest.raises(StepFailed):
        run.bundle_key()
    # An approved tag that is not written canonically lets no matching answer through.
    run.record, said, run.engine_version = {"engine_tag": "v01.2.3"}, "01.2.3\n", ""
    with pytest.raises(StepFailed) as caught:
        run.bundle_key()
    assert (caught.value.code, run.engine_version) == ("smoke_engine_version", "")
    run.record, said = {"engine_tag": "v0.27.0"}, "0.27.0\n"
    run.bundle_key()
    assert run.engine_version == "0.27.0"


def test_the_loopback_server_logs_no_request(tmp_path, capsys) -> None:
    with smoke_install._serve(tmp_path) as base:
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/absent?token=CREDENTIAL-SENTINEL", timeout=10)
    out, err = capsys.readouterr()
    assert "CREDENTIAL-SENTINEL" not in out + err
