"""AT-M5: no text of an installer's child reaches a stream, a summary, a row or a file."""

from __future__ import annotations

import json
import os
import shlex
import shutil

import pytest
from packaging_tools import smoke_install
from tests.unit.release.smoke_published._published_fixture import (
    needs_installer,
    release,  # noqa: F401
    script,
)

pytestmark = needs_installer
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


@pytest.mark.parametrize("mode", ["published", "local"])
def test_the_offline_install(release, capsys, monkeypatch, mode: str) -> None:  # noqa: F811
    _failing_tar(release, monkeypatch, "true")
    argv = release.argv() if mode == "published" else release.candidate_argv()
    summary = _silent(release, capsys, argv)
    assert summary["steps"]["install"] == "fail"


def test_the_online_install(release, capsys, monkeypatch) -> None:  # noqa: F811
    _failing_tar(release, monkeypatch, '[ -n "${DECOY_VERSION_URL:-}" ]')
    summary = _silent(release, capsys, release.argv())
    assert summary["steps"]["install"] == "pass"
    assert summary["steps"]["online_install"] == "fail"
