"""The release runbook stays true to the tools: its commands parse, its codes exist, and the alarm
script it gives does what the page says."""

from __future__ import annotations

import importlib
import os
import re
import shlex
import stat
import subprocess
from pathlib import Path

import pytest
from packaging_tools.release_codes import ReleaseCode
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._stage_fixture import ROOT
from tests.unit.release.pipeline.documents import _doc_fixture as fix

RUNBOOK = ROOT / "docs" / "release" / "runbook.md"
SCRIPT = "scripts/release/release_pipeline.py "
VALUES = {"YOUR_NUMBER": "7", "SERIAL": "7"}


@pytest.fixture(scope="module")
def text() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def _blocks(text: str) -> list[str]:
    return re.findall(r"^```(?:\w+)?\n(.*?)^```$", text, re.S | re.M)


def test_every_pipeline_command_parses(text) -> None:
    pipeline = load_rel("release_pipeline")
    joined = "\n".join(_blocks(text)).replace("\\\n", " ")
    lines = [ln.split(SCRIPT, 1)[1] for ln in joined.splitlines() if SCRIPT in ln]
    assert len(lines) == 4
    for line in lines:
        name, *argv = shlex.split(line.split(";")[0])
        module = importlib.import_module(f"rel_commands.{name.replace('-', '_')}")
        parser = pipeline._Parser()
        module.add_arguments(parser)
        parser.parse_args([VALUES.get(arg, arg) for arg in argv])


def test_the_code_table_names_real_codes_and_every_code_of_a_dispatch(text) -> None:
    table = text.split("## What a code means")[1].split("\n## ")[0]
    named = {
        code
        for line in table.splitlines()
        if line.startswith("| `")
        for code in re.findall(r"`([a-z0-9_]+)`", line.split("|")[1])
    }
    registered = {member.value for member in ReleaseCode}
    assert named <= registered
    prefixes = ("publish_", "rollback_", "channel_", "web_", "dispatch_", "run_")
    assert {code for code in registered if code.startswith(prefixes)} <= named


@pytest.mark.parametrize(
    "heading",
    [
        "A half-uploaded file",
        "A conflicting draft",
        "A wrong byte after publishing",
        "A rotated key",
        "A website branch without a pull request",
        "A red tag run",
        "A red published smoke",
        "The first release cannot be used",
        "A signature or deployment alarm",
    ],
)
def test_each_leftover_state_has_a_section(text, heading: str) -> None:
    body = text.split(f"### {heading}\n")[1].split("\n#")[0]
    assert "\n1. " in body or "You see" in body or "Delete" in body


def _program(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.mark.parametrize(
    ("check", "pull", "day", "message"),
    [
        (0, 0, 3, None),
        (0, 0, 1, "manual Decoy update channel ok"),
        (1, 0, 1, "ALARM"),
        (1, 0, 3, "ALARM"),
        (0, 1, 3, "ALARM"),
    ],
    ids=["quiet", "weekly", "red-monday", "red", "stale-checkout"],
)
def test_the_alarm_script(text, tmp_path, check: int, pull: int, day: int, message) -> None:
    (body,) = [block for block in _blocks(text) if "channel-alarm.sh CHECKOUT" in block]
    script = tmp_path / "channel-alarm.sh"
    script.write_text(body, encoding="utf-8")
    checkout, posted = tmp_path / "decoy", tmp_path / "posted"
    seen = tmp_path / "seen"
    _program(checkout / ".venv/bin/python", f'echo "$*" > {seen}\nexit {check}\n')
    _program(tmp_path / "bin/git", f"exit {pull}\n")
    _program(tmp_path / "bin/date", f"echo {day}\n")
    notify = _program(tmp_path / "notify", f'echo "$*" >> {posted}\n')
    env = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    subprocess.run(["bash", str(script), str(checkout), str(notify)], env=env, check=True)
    lines = posted.read_text(encoding="utf-8").splitlines() if posted.exists() else []
    if message is None:
        assert lines == []
    else:
        assert len(lines) == 1 and message in lines[0]
    if not pull:
        assert (
            seen.read_text(encoding="utf-8").strip() == f"{SCRIPT}check-channel --fail-below 10d1s"
        )


def test_the_alarm_script_posts_when_the_checkout_is_gone(text, tmp_path) -> None:
    """The test alarm of the page."""
    (body,) = [block for block in _blocks(text) if "channel-alarm.sh CHECKOUT" in block]
    script, posted = tmp_path / "channel-alarm.sh", tmp_path / "posted"
    script.write_text(body, encoding="utf-8")
    notify = _program(tmp_path / "notify", f'echo "$*" >> {posted}\n')
    subprocess.run(
        ["bash", str(script), str(tmp_path / "none"), str(notify)], check=True, capture_output=True
    )
    assert "ALARM" in posted.read_text(encoding="utf-8")


@pytest.mark.parametrize("cell", ["good", "merged-side", "stale-refs"])
def test_the_tag_check_prints_a_commit_only_when_all_of_it_holds(
    text, tmp_path, monkeypatch, cell: str
) -> None:
    (body,) = [block for block in _blocks(text) if "refs/release-check/tag" in block]
    fix.make_checkout(tmp_path, monkeypatch, tags=("v0.1.0",))
    origin, here = tmp_path / "checkout", tmp_path / "here"
    head = fix.git(origin, "rev-parse", "HEAD")
    fix.git(tmp_path, "clone", "-q", str(origin), str(here))
    script = ["bash", "-c", body]
    wanted = f"{head}\n"
    if cell == "merged-side":
        fix.git(origin, "checkout", "-q", "-b", "side")
        fix.git(origin, "commit", "-q", "--allow-empty", "-m", "side")
        fix.git(origin, "tag", "-f", "v0.1.0")
        fix.git(origin, "checkout", "-q", "main")
        fix.git(origin, "merge", "-q", "--no-ff", "-m", "merge", "side")
        wanted = ""
    elif cell == "stale-refs":
        subprocess.run(script, cwd=here, check=True, capture_output=True)
        origin.rename(tmp_path / "gone")
        wanted = ""
    done = subprocess.run(script, cwd=here, capture_output=True, text=True)
    assert done.stdout == wanted and (done.returncode == 0) is (cell == "good")
