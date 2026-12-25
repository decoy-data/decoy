"""H1: the exact argv and environment the launcher builds, run through `qa-entry.sh`.

A fake agent CLI records what it receives and a fake `id` makes the caller a normal user.
`argv.tester_run` is the only source of the entry's arguments and environment, so a change to
either side that breaks the other turns these tests red. The token comes from the mounted file.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from scripts.qa.sandbox import argv
from tests.unit.qa._paths import QA_SCRIPTS
from tests.unit.qa.test_argv import BRIEF_IN_IMAGE, DIGEST, SPEC, TOPO

ENTRY_SH = QA_SCRIPTS / "image" / "qa-entry.sh"
TOKEN = "tok-9f2c4e7a1b"
BRIEF = "Mission: explore the install.\nSecond line.\n"
FAKE_AGENT = """#!/bin/sh
out={out}
: > "$out/args"
for a in "$@"; do printf '%s\\0' "$a" >> "$out/args"; done
printf '%s' "${{QA_INBOX-UNSET}}" > "$out/QA_INBOX"
printf '%s' "${{QA_FINDING_IDS-UNSET}}" > "$out/QA_FINDING_IDS"
printf '%s' "${{CLAUDE_CODE_OAUTH_TOKEN-UNSET}}" > "$out/CLAUDE_CODE_OAUTH_TOKEN"
printf '%s' "${{HTTPS_PROXY-UNSET}}" > "$out/HTTPS_PROXY"
printf '%s' "${{HOME-UNSET}}" > "$out/HOME"
printf '%s' "${{PATH-UNSET}}" > "$out/PATH"
printf '%s' "${{QA_CLI_VERSION-UNSET}}" > "$out/QA_CLI_VERSION"
printf '%s' "${{QA_FAULT_DIR-UNSET}}" > "$out/QA_FAULT_DIR"
"""


@dataclass
class Box:
    root: Path
    script: Path
    token_file: Path

    def run(
        self, args: list[str], env: dict[str, str], stdin: bytes = b""
    ) -> subprocess.CompletedProcess[bytes]:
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

    def agent_args_raw(self) -> list[bytes]:
        return (self.root / "out" / "args").read_bytes().split(b"\0")[:-1]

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
        # Logs every argument `env` receives, then runs the real one: no argv may hold the token.
        "env": f'#!/bin/sh\nprintf "%s\\n" "$@" >> {tmp_path / "out" / "env-argv"}\nexec /usr/bin/env "$@"\n',
        "id": "#!/bin/sh\necho 1000\n",
        "claude": FAKE_AGENT.format(out=tmp_path / "out"),
        "qa-submit": f'#!/bin/sh\nexec {sys.executable} {QA_SCRIPTS / "image" / "qa-submit.py"} "$@"\n',
    }
    for name, text in fakes.items():
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "decoy").write_text('#!/bin/sh\necho "decoy 1.0.0"\n')
    (bundle / "decoy").chmod(0o755)
    token_file = tmp_path / "agent-token"
    token_file.write_text(TOKEN + "\n")
    text = ENTRY_SH.read_text()
    assert argv.IN_TOKEN in text, "the entry reads the token path the argv table mounts"
    script = tmp_path / "qa-entry.sh"
    assert argv.IN_BUNDLE in text, "the entry puts the bundle folder on its PATH"
    assert f"fault_dir={argv.IN_FAULT}\n" in text, (
        "the entry names the fault volume the argv mounts"
    )
    script.write_text(
        text.replace(argv.IN_TOKEN, str(token_file))
        .replace(argv.IN_BUNDLE, str(bundle))
        .replace(f"fault_dir={argv.IN_FAULT}\n", f"fault_dir={tmp_path / 'fault'}\n")
    )
    return Box(tmp_path, script, token_file)


def linux_call() -> tuple[list[str], dict[str, str]]:
    """The entry arguments and environment `podman run` gives the image's ENTRYPOINT."""
    cmd = argv.tester_run(SPEC, TOPO)
    pairs = [cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == "--env"]
    return cmd[cmd.index(DIGEST) + 1 :], dict(p.split("=", 1) for p in pairs)


def test_linux_the_launcher_argv_reaches_the_agent_with_the_brief_and_the_ids(box: Box) -> None:
    args, env = linux_call()
    assert args[0] == BRIEF_IN_IMAGE
    done = box.run(box.local(args, "/opt/qa"), env, stdin=b"not-the-token\n")
    assert done.returncode == 0, done.stderr
    assert box.agent_args() == ["-p", BRIEF.rstrip("\n"), "--permission-mode", "bypassPermissions"]
    assert box.got("QA_FINDING_IDS") == ",".join(SPEC.ids)
    assert box.got("QA_INBOX") == "/work/inbox" == argv.IN_INBOX
    assert box.got("HTTPS_PROXY") == env["HTTPS_PROXY"] and box.got("HOME") == "/work"
    assert box.got("CLAUDE_CODE_OAUTH_TOKEN") == TOKEN, "the token comes from the mounted file"


def test_the_ids_have_one_source_the_arguments(box: Box) -> None:
    args, env = linux_call()
    env = {**env, "QA_FINDING_IDS": "p1-zzzzzz"}  # a stale value must not survive
    box.run(box.local(args, "/opt/qa"), env)
    assert box.got("QA_FINDING_IDS") == ",".join(SPEC.ids)


def test_the_entry_is_not_named_twice_the_old_tail_is_refused(box: Box) -> None:
    """The launcher once sent `[entry, charter]` after an image that already has the entrypoint."""
    _, env = linux_call()
    done = box.run([argv.ENTRY, SPEC.charter], env)
    assert done.returncode == 78 and not (box.root / "out" / "args").exists()


def test_the_entry_constants_match_the_argv_table() -> None:
    text = ENTRY_SH.read_text()
    assert f"inbox={argv.IN_INBOX}\n" in text
    assert argv.IN_TOKEN in text
    assert f"guest_path={argv.GUEST_PATH}\n" in text
    assert f"fault_dir={argv.IN_FAULT}\n" in text


def test_the_agent_runs_with_the_bundle_first_on_a_clean_path(box: Box) -> None:
    args, env = linux_call()
    assert box.run(box.local(args, "/opt/qa"), env).returncode == 0
    path = box.got("PATH").split(":")
    assert path[0] == str(box.root / "bundle") and path[1:] == argv.GUEST_PATH.split(":")[1:]
    assert box.got("QA_CLI_VERSION") == "UNSET", "the expected version is not passed to the agent"


def test_no_process_argument_holds_the_token(box: Box) -> None:
    """The token is read inside the clean environment, so `env` never receives it."""
    args, env = linux_call()
    assert box.run(box.local(args, "/opt/qa"), env).returncode == 0
    logged = (box.root / "out" / "env-argv").read_text()
    assert logged and TOKEN not in logged
    assert TOKEN not in b" ".join(box.agent_args_raw()).decode()
    assert box.got("CLAUDE_CODE_OAUTH_TOKEN") == TOKEN


@pytest.mark.parametrize("mounted", [True, False])
def test_the_fault_directory_is_named_only_when_the_volume_is_mounted(
    box: Box, mounted: bool
) -> None:
    args, env = linux_call()
    if mounted:
        (box.root / "fault").mkdir()
    assert box.run(box.local(args, "/opt/qa"), env).returncode == 0
    assert box.got("QA_FAULT_DIR") == (str(box.root / "fault") if mounted else "UNSET")


@pytest.mark.parametrize(
    "shown", ["decoy 1.0.00", "decoy 1.0.01", "decoy 11.0.0", "1.0.0", "decoy 1.0.0 extra"]
)
def test_the_version_must_be_the_whole_canonical_line(box: Box, shown: str) -> None:
    """A bundle whose version only contains the expected one (or shares its prefix) is refused."""
    args, env = linux_call()
    assert env["QA_CLI_VERSION"] == "1.0.0"
    (box.root / "bundle" / "decoy").write_text(f'#!/bin/sh\necho "{shown}"\n')
    done = box.run(box.local(args, "/opt/qa"), env)
    assert done.returncode == 78 and not (box.root / "out" / "args").exists()


@pytest.mark.parametrize("what", ["wrong version", "no decoy", "no version set"])
def test_a_bundle_that_does_not_run_or_is_another_version_refuses_with_78_before_the_agent(
    box: Box, what: str
) -> None:
    args, env = linux_call()
    if what == "wrong version":
        env = {**env, "QA_CLI_VERSION": "2.0.0"}
    elif what == "no decoy":
        (box.root / "bundle" / "decoy").unlink()
    else:
        env = {k: v for k, v in env.items() if k != "QA_CLI_VERSION"}
    done = box.run(box.local(args, "/opt/qa"), env)
    assert done.returncode == 78 and not (box.root / "out" / "args").exists()


def test_a_missing_token_a_missing_brief_and_a_wrong_inbox_each_refuse_with_78(box: Box) -> None:
    args, env = linux_call()
    local = box.local(args, "/opt/qa")
    box.token_file.unlink()
    assert box.run(local, env).returncode == 78
    box.token_file.write_text(TOKEN + "\n")
    assert box.run([str(box.root / "nope.md"), *args[1:]], env).returncode == 78
    assert box.run(local, {**env, "QA_INBOX": "/elsewhere"}).returncode == 78
    assert not (box.root / "out" / "args").exists()


SETTINGS_DIR = ".cl" + "aude"  # in two parts, so this file names no tool folder
MANAGED = "/etc/" + "claude-code/managed-settings.json"


@pytest.mark.parametrize(
    "rel",
    [
        f"home/{SETTINGS_DIR}/settings.json",
        f"home/{SETTINGS_DIR}/settings.local.json",
        "managed-settings.json",
    ],
)
def test_an_agent_settings_file_refuses_before_the_agent(box: Box, rel: str) -> None:
    """Each of the three settings paths is refused; the same box without the file runs the agent."""
    text = box.script.read_text()
    moved = {'home=$(dirname "$inbox")\n': f"home={box.root / 'home'}\n"}
    moved[MANAGED] = str(box.root / "managed-settings.json")
    for old, new in moved.items():
        assert old in text, old
        text = text.replace(old, new)
    box.script.write_text(text)
    args, env = linux_call()
    local = box.local(args, "/opt/qa")
    planted = box.root / rel
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("{}\n")
    done = box.run(local, env)
    assert done.returncode == 78 and b"an agent settings file exists" in done.stderr
    assert not (box.root / "out" / "args").exists()
    planted.unlink()
    assert box.run(local, env).returncode == 0
