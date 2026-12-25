"""AT-M3: which mode a command line reaches."""

from __future__ import annotations

import shutil

import pytest
from packaging_tools import candidate as cand
from packaging_tools import smoke_install, smoke_published
from tests.unit.release.smoke_published._published_fixture import (
    HOST,
    needs_installer,
    release,  # noqa: F401
    run_smoke,
)

TARGET = HOST or "linux-x86_64"


@pytest.mark.parametrize(
    "argv",
    [
        ["--from-published", "--evidence", "e", "--target", TARGET],
        ["--evidence=e", "--target=" + TARGET, "--from-published"],
    ],
    ids=["spaces", "equals"],
)
def test_a_published_command_line_reaches_the_published_mode(monkeypatch, argv) -> None:
    seen: list[list[str]] = []

    def published_main(args, *, serve) -> int:
        assert serve is smoke_install._serve
        seen.append(args)
        return 7

    monkeypatch.setattr(smoke_published, "published_main", published_main)
    assert smoke_install.main(argv) == 7
    assert seen == [argv]


@pytest.mark.parametrize(
    "flag", ["--from-dist", "--candidate", "--pubkey", "--python-archive", "--wheels"]
)
def test_the_published_mode_refuses_the_other_modes_flags(tmp_path, capsys, flag: str) -> None:
    argv = ["--from-published", "--evidence", str(tmp_path), "--target", TARGET, f"{flag}=x"]
    assert smoke_install.main(argv) == 2
    out, err = capsys.readouterr()
    assert out == "" and f"{flag} does not belong to the published smoke" in err


@pytest.mark.parametrize(
    ("argv", "text"),
    [
        (["--from-published", "--target", TARGET], "needs --evidence and --target"),
        (["--from-published", "--evidence", "."], "needs --evidence and --target"),
        (["--from-published", "--evidence", "absent", "--target", TARGET], "--evidence must be"),
        (["--from-published", "--evidence", ".", "--target", "windows-x86_64"], "gated"),
        (
            ["--from-published", "--evidence", ".", "--target", TARGET, "--version-doc", "x.json"],
            "--version-doc must be",
        ),
        (["--from-published", "--evidence", ".", "--target", TARGET, "--keep"], "--keep"),
        (["--from-published", "--evid", ".", "--target", TARGET], "unrecognized"),
    ],
    ids=["no-evidence", "no-target", "absent-evidence", "windows", "bad-doc", "keep", "abbrev"],
)
def test_published_usage_errors(capsys, argv: list[str], text: str) -> None:
    assert smoke_install.main(argv) == 2
    assert text in capsys.readouterr().err


def test_published_needs_curl_and_no_key_override(tmp_path, capsys, monkeypatch) -> None:
    argv = ["--from-published", "--evidence", str(tmp_path), "--target", TARGET]
    monkeypatch.setenv("DECOY_RELEASE_PUBKEY_FILE", "x")
    assert smoke_install.main(argv) == 2
    assert "DECOY_RELEASE_PUBKEY_FILE" in capsys.readouterr().err
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE")
    if HOST is not None:
        monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)
        assert smoke_install.main(argv) == 2
        assert "needs curl" in capsys.readouterr().err


def test_the_local_mode_keeps_its_usage_text(capsys) -> None:
    assert smoke_install.main(["--from-dist", "d", "--target", TARGET]) == 2
    assert "candidate mode needs --from-dist, --candidate" in capsys.readouterr().err


def test_the_build_smoke_still_dispatches(capsys) -> None:
    with pytest.raises(SystemExit) as caught:
        smoke_install.main([])
    assert caught.value.code == 2
    assert "--python-archive" in capsys.readouterr().err


@needs_installer
@pytest.mark.parametrize("equals", [False, True], ids=["spaces", "equals"])
def test_a_successful_local_run(release, capsys, equals: bool) -> None:  # noqa: F811
    argv = release.candidate_argv()
    if equals:
        argv = [f"{argv[i]}={argv[i + 1]}" for i in range(0, len(argv), 2)]
    rc, summary, err = run_smoke(argv, capsys)
    assert rc == 0, err
    assert summary["steps"] == dict.fromkeys(cand.SMOKE_STEPS, "pass")
    assert "source" not in summary and "channel_sha256" not in summary
    assert release.downloads == []
