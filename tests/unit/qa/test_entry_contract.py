"""H1: the exact argv and environment the launcher builds, run through `qa-entry.sh`.

A fake agent CLI records what it receives, a fake `id` makes the caller a normal user and a fake
`uname` picks the platform. `argv.tester_run` (Linux) and `argv.exec_run` (macOS) are the only
source of the entry's arguments and environment, so a change to either side that breaks the other
turns these tests red. The token comes from the mounted file on Linux and from stdin on macOS.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from scripts.qa.sandbox import argv
from tests.unit.qa._paths import QA_SCRIPTS
from tests.unit.qa.test_argv import BRIEF_IN_GUEST, BRIEF_IN_IMAGE, DIGEST, SPEC, TOPO

ENTRY_SH = QA_SCRIPTS / "image" / "qa-entry.sh"
TOKEN = "tok-9f2c4e7a1b"
BRIEF = "Mission: explore the install.\nSecond line.\n"
RECORDED = ("QA_INBOX", "QA_FINDING_IDS", "CLAUDE_CODE_OAUTH_TOKEN", "HTTPS_PROXY", "HOME")
FAKE_AGENT = """#!/bin/sh
out={out}
: > "$out/args"
for a in "$@"; do printf '%s\\0' "$a" >> "$out/args"; done
printf '%s' "${{QA_INBOX-UNSET}}" > "$out/QA_INBOX"
printf '%s' "${{QA_FINDING_IDS-UNSET}}" > "$out/QA_FINDING_IDS"
printf '%s' "${{CLAUDE_CODE_OAUTH_TOKEN-UNSET}}" > "$out/CLAUDE_CODE_OAUTH_TOKEN"
printf '%s' "${{HTTPS_PROXY-UNSET}}" > "$out/HTTPS_PROXY"
printf '%s' "${{HOME-UNSET}}" > "$out/HOME"
"""


@dataclass
class Box:
    root: Path
    script: Path
    token_file: Path

    def run(
        self, args: list[str], env: dict[str, str], system: str, stdin: bytes = b""
    ) -> subprocess.CompletedProcess[bytes]:
        (self.root / "uname").write_text(f"#!/bin/sh\necho {system}\n")
        (self.root / "uname").chmod(0o755)
        full = {"PATH": f"{self.root}:/usr/bin:/bin", **env}
        return subprocess.run(
            ["/bin/sh", str(self.script), *args], env=full, input=stdin,
            capture_output=True, cwd=self.root, check=False,
        )  # fmt: skip

    def got(self, name: str) -> str:
        return (self.root / "out" / name).read_text()

    def agent_args(self) -> list[str]:
        raw = (self.root / "out" / "args").read_bytes()
        return [a.decode() for a in raw.split(b"\0")[:-1]]

    def local(self, args: list[str], share: str) -> list[str]:
        """The brief path inside the sandbox, moved to where this test put the brief file."""
        assert args[0].startswith(f"{share}/briefs/"), args[0]
        return [args[0].replace(share, str(self.root / "share"), 1), *args[1:]]


@pytest.fixture()
def box(tmp_path: Path) -> Box:
    (tmp_path / "out").mkdir()
    (tmp_path / "share" / "briefs").mkdir(parents=True)
    (tmp_path / "share" / "briefs" / "p1-solo-developer.md").write_text(BRIEF)
    fakes = {
        "id": "#!/bin/sh\necho 1000\n",
        "claude": FAKE_AGENT.format(out=tmp_path / "out"),
        "qa-submit": f'#!/bin/sh\nexec {sys.executable} {QA_SCRIPTS / "image" / "qa-submit.py"} "$@"\n',
    }
    for name, text in fakes.items():
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    token_file = tmp_path / "agent-token"
    token_file.write_text(TOKEN + "\n")
    text = ENTRY_SH.read_text()
    assert argv.IN_TOKEN in text, "the entry reads the token path the argv table mounts"
    script = tmp_path / "qa-entry.sh"
    script.write_text(text.replace(argv.IN_TOKEN, str(token_file)))
    return Box(tmp_path, script, token_file)


def linux_call() -> tuple[list[str], dict[str, str]]:
    """The entry arguments and environment `podman run` gives the image's ENTRYPOINT."""
    cmd = argv.tester_run(SPEC, TOPO)
    pairs = [cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == "--env"]
    return cmd[cmd.index(DIGEST) + 1 :], dict(p.split("=", 1) for p in pairs)


def mac_call() -> tuple[list[str], dict[str, str]]:
    """The entry arguments and environment `tart exec ... env K=V qa-entry ...` gives the command."""
    cmd = argv.exec_run("qa-pass-1-p1", SPEC.charter, SPEC.ids, TOPO)
    at = cmd.index(argv.ENTRY)
    pairs = cmd[cmd.index("env") + 1 : at]
    return cmd[at + 1 :], dict(p.split("=", 1) for p in pairs)


def test_linux_the_launcher_argv_reaches_the_agent_with_the_brief_and_the_ids(box: Box) -> None:
    args, env = linux_call()
    assert args[0] == BRIEF_IN_IMAGE
    done = box.run(box.local(args, "/opt/qa"), env, "Linux", stdin=b"not-the-token\n")
    assert done.returncode == 0, done.stderr
    assert box.agent_args() == ["-p", BRIEF.rstrip("\n"), "--permission-mode", "bypassPermissions"]
    assert box.got("QA_FINDING_IDS") == ",".join(SPEC.ids)
    assert box.got("QA_INBOX") == "/work/inbox" == argv.IN_INBOX
    assert box.got("HTTPS_PROXY") == env["HTTPS_PROXY"] and box.got("HOME") == "/work"
    assert box.got("CLAUDE_CODE_OAUTH_TOKEN") == TOKEN, "the token comes from the mounted file"


def test_mac_the_launcher_argv_reaches_the_agent_with_the_brief_and_the_ids(box: Box) -> None:
    args, env = mac_call()
    assert args[0] == BRIEF_IN_GUEST
    done = box.run(box.local(args, argv.GUEST_SHARE), env, "Darwin", stdin=f"{TOKEN}\n".encode())
    assert done.returncode == 0, done.stderr
    assert box.agent_args() == ["-p", BRIEF.rstrip("\n"), "--permission-mode", "bypassPermissions"]
    assert box.got("QA_FINDING_IDS") == ",".join(SPEC.ids)
    assert box.got("QA_INBOX") == f"{argv.GUEST_HOME}/inbox"
    assert box.got("HTTPS_PROXY") == env["HTTPS_PROXY"]
    assert box.got("CLAUDE_CODE_OAUTH_TOKEN") == TOKEN, "the token comes from stdin"


def test_the_two_platforms_hand_the_entry_the_same_argument_shape(box: Box) -> None:
    (lin, _), (mac, _) = linux_call(), mac_call()
    assert lin[1:] == mac[1:] == list(SPEC.ids)
    assert lin[0].endswith("/briefs/p1-solo-developer.md")
    assert mac[0].endswith("/briefs/p1-solo-developer.md")


def test_the_ids_have_one_source_the_arguments(box: Box) -> None:
    args, env = linux_call()
    env = {**env, "QA_FINDING_IDS": "p1-zzzzzz"}  # a stale value must not survive
    box.run(box.local(args, "/opt/qa"), env, "Linux")
    assert box.got("QA_FINDING_IDS") == ",".join(SPEC.ids)


def test_the_entry_is_not_named_twice_the_old_tail_is_refused(box: Box) -> None:
    """The launcher once sent `[entry, charter]` after an image that already has the entrypoint."""
    _, env = linux_call()
    done = box.run([argv.ENTRY, SPEC.charter], env, "Linux")
    assert done.returncode == 78 and not (box.root / "out" / "args").exists()


def test_the_entry_constants_match_the_argv_table() -> None:
    text = ENTRY_SH.read_text()
    assert f"inbox={argv.IN_INBOX};" in text and f"inbox={argv.GUEST_HOME}/inbox;" in text
    assert argv.IN_TOKEN in text


def test_a_missing_token_a_missing_brief_and_a_wrong_inbox_each_refuse_with_78(box: Box) -> None:
    args, env = linux_call()
    local = box.local(args, "/opt/qa")
    box.token_file.unlink()
    assert box.run(local, env, "Linux").returncode == 78
    box.token_file.write_text(TOKEN + "\n")
    assert box.run([str(box.root / "nope.md"), *args[1:]], env, "Linux").returncode == 78
    assert box.run(local, {**env, "QA_INBOX": "/elsewhere"}, "Linux").returncode == 78
    mac_args, mac_env = mac_call()
    assert box.run(box.local(mac_args, argv.GUEST_SHARE), mac_env, "Darwin").returncode == 78
    assert not os.path.exists(box.root / "out" / "args")
