"""AT-O1: no release runner passes a child's output on.

Each case starts a real child that writes a credential sentinel to both streams and exits 1, and
reads the captured file descriptors, so inherited streams are seen.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel

SENTINEL = "https://user:SENTINEL-do-not-print@example.invalid/x"
NOISY = f"import sys; print({SENTINEL!r}); print({SENTINEL!r}, file=sys.stderr); sys.exit(1)"


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _no_child_text(capfd) -> str:
    out, err = capfd.readouterr()
    assert "SENTINEL" not in out + err
    return out + err


def test_run_tool_prints_the_tool_and_the_exit_code_only(tmp_path, capfd) -> None:
    rel = load_rel("_rel_inputs")
    stub = _script(tmp_path / "python3", NOISY)
    done = rel._run_tool([str(stub), "--version"], bundled_python=stub)
    assert done.returncode == 1
    assert _no_child_text(capfd) == "release tool: python3 exit 1\n"


def test_run_tool_still_returns_stdout_on_success(tmp_path, capfd) -> None:
    rel = load_rel("_rel_inputs")
    stub = _script(tmp_path / "python3", "import sys; print('ok'); print('noise', file=sys.stderr)")
    done = rel._run_tool([str(stub), "--version"], bundled_python=stub)
    assert (done.returncode, done.stdout) == (0, "ok\n")
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize("code", [0, 1], ids=["success", "failure"])
def test_run_tool_never_decodes_stderr(tmp_path, capfd, code: int) -> None:
    rel = load_rel("_rel_inputs")
    body = f"import os, sys; print('ok'); os.write(2, b'\\xff\\xfe'); sys.exit({code})"
    stub = _script(tmp_path / "python3", body)
    done = rel._run_tool([str(stub), "--version"], bundled_python=stub)
    assert (done.returncode, done.stdout) == (code, "ok\n")


def test_build_bundle_run_prints_the_tool_and_the_exit_code_only(tmp_path, capfd) -> None:
    stub = _script(tmp_path / "noisy-tool", NOISY)
    with pytest.raises(subprocess.CalledProcessError):
        build_bundle._run([str(stub)])
    assert _no_child_text(capfd) == "release tool: noisy-tool exit 1\n"


def _fake_gh(tmp_path: Path, monkeypatch, body: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _script(bin_dir / "gh", body)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


VIEW = (re.compile(r"release view v[0-9.]+"),)


def test_run_gh_fails_with_nothing_from_the_child(tmp_path, monkeypatch, capfd) -> None:
    _fake_gh(tmp_path, monkeypatch, NOISY)
    gh = load_rel("_rel_gh")
    with pytest.raises(StepFailed) as caught:
        gh.run_gh(["release", "view", "v1.0.0"], token="t", allowed=VIEW)
    assert caught.value.args == ("release_tool_failed",)
    assert caught.value.__context__ is None
    assert _no_child_text(capfd) == ""


def test_run_gh_gives_the_child_a_fixed_environment(tmp_path, monkeypatch, capfd) -> None:
    body = "import json, os; print(json.dumps([dict(os.environ), os.getcwd()]))"
    _fake_gh(tmp_path, monkeypatch, body)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", "never-inherited")
    monkeypatch.setenv("GH_HOST", "example.invalid")
    gh = load_rel("_rel_gh")
    import json

    env, cwd = json.loads(
        gh.run_gh(["release", "view", "v1.0.0"], token="tok", allowed=VIEW, cwd=tmp_path)
    )
    added_by_the_child = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    assert set(env) - added_by_the_child == {"PATH", "LC_ALL", "LANG", "HOME", "GH_TOKEN"}
    assert env["GH_TOKEN"] == "tok" and env["HOME"] != os.environ["HOME"]
    assert not Path(env["HOME"]).exists()
    assert Path(cwd).resolve() == tmp_path.resolve()
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    "args",
    [
        ["release", "delete", "v1.0.0"],
        ["release", "view", "v1.0.0", "--web"],
        ["release", "view", "v1.0.0\n"],
        [],
    ],
    ids=["other-verb", "extra-flag", "newline", "empty"],
)
def test_run_gh_refuses_a_shape_outside_the_list(tmp_path, monkeypatch, args) -> None:
    marker = tmp_path / "ran"
    _fake_gh(tmp_path, monkeypatch, f"open({str(marker)!r}, 'w').close()")
    gh = load_rel("_rel_gh")
    with pytest.raises(StepFailed) as caught:
        gh.run_gh(args, token="t", allowed=VIEW)
    assert caught.value.args == ("release_tool_refused",)
    assert not marker.exists()


def test_run_gh_without_gh_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    gh = load_rel("_rel_gh")
    with pytest.raises(StepFailed) as caught:
        gh.run_gh(["release", "view", "v1.0.0"], token="t", allowed=VIEW)
    assert caught.value.args == ("release_tool_failed",)


def test_run_gh_refuses_an_empty_token(tmp_path, monkeypatch) -> None:
    marker = tmp_path / "ran"
    _fake_gh(tmp_path, monkeypatch, f"open({str(marker)!r}, 'w').close()")
    gh = load_rel("_rel_gh")
    with pytest.raises(StepFailed) as caught:
        gh.run_gh(["release", "view", "v1.0.0"], token="", allowed=VIEW)
    assert caught.value.args == ("release_tool_refused",)
    assert not marker.exists()
