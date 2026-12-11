"""AT-10 (launcher): the command line over fakes. No container or guest starts.

The launcher takes the node lock, recovers, issues tester-scoped ids, runs the lifecycle, sends
every candidate through `findings.write` with the token as a needle and prints counts and ids.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import os
from pathlib import Path

import pytest
from scripts.qa import findings, launch, sweep
from scripts.qa.sandbox import Result, SandboxError, candidates, capacity, token
from tests.unit.qa._paths import BRIEFS, QA_SCRIPTS
from tests.unit.qa.test_candidates import candidate_text
from tests.unit.qa.test_lifecycle import IMAGE, Node, module_sums

TOKEN = "tok-9f2c4e7a1b"


class Podman(Node):
    """Writes one clean finding per issued id into the mounted inbox, like a good tester."""

    def __init__(self, leak: str = "") -> None:
        super().__init__()
        self.leak = leak

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        if cmd[:2] == ["podman", "inspect"]:
            return Result(0, b"10.89.7.2\n")
        if cmd[:2] == ["podman", "run"] and "sha256sum" in cmd:
            return Result(0, module_sums("/opt/qa"))
        if cmd[:3] == ["podman", "run", "--rm"]:
            vol = next(c for c in cmd if c.endswith(":/work/inbox"))
            inbox = Path(vol.split(":")[0])
            ids = cmd[cmd.index(IMAGE) + 2 :]  # the entry arguments: the brief, then the ids
            for ident in ids:
                text = candidate_text(id=ident, actual=f"saw {self.leak}" if self.leak else "x")
                (inbox / f"{ident}.toml").write_text(text)
            os.write(kw["stdout_fd"], b"captured output with a value\n")  # type: ignore[arg-type]
        return Result(0)


@pytest.fixture()
def args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> argparse.Namespace:
    monkeypatch.setattr(token, "read_token", lambda *a, **k: TOKEN)
    run_root = tmp_path / "run"
    run_root.mkdir(mode=0o700)
    run_root.chmod(0o700)
    pass_dir = run_root / "pass-1"
    pass_dir.mkdir(mode=0o700)
    pass_dir.chmod(0o700)
    (pass_dir / "needles.txt").write_text("qamark0042\n")
    refusal = sweep.RefusalSet.build(["Zelda Quinn", datetime.date(2020, 1, 2)])
    (pass_dir / "refusal.json").write_text(refusal.dumps())
    ctx = findings.HarnessContext(
        tester="p1", layer="L1", persona="", group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
    )  # fmt: skip
    (tmp_path / "ctx.toml").write_bytes(ctx.dumps())
    return argparse.Namespace(
        tester="p1", brief="p1-solo-developer", pass_id="pass-1", run_root=run_root,
        findings_root=tmp_path / "findings", context=tmp_path / "ctx.toml", platform="linux",
        image=IMAGE, bundle=tmp_path / "b", docs=tmp_path / "d", corpus=[], evidence=None,
        briefs=BRIEFS,
        ids=2, time_box=1,
    )  # fmt: skip


def test_a_run_publishes_every_candidate_and_prints_only_counts_and_ids(args) -> None:
    line = launch.launch(args, run=Podman(), sleep=lambda s: None)
    assert line.startswith("tester=p1 findings=2 issued=2 exit=ok ids=p1-")
    assert "value" not in line and "captured" not in line
    assert len([n for n in os.listdir(args.findings_root / "pass-1") if n.endswith(".toml")]) == 2
    capture = args.run_root / "pass-1" / "p1" / "capture-0.log"
    assert capture.read_bytes().startswith(b"captured") and capture.stat().st_mode & 0o777 == 0o600
    assert not (args.run_root / "pass-1" / "p1" / "inbox").exists()


@pytest.mark.parametrize("leak", ["qamark0042", TOKEN])
def test_a_candidate_with_a_needle_or_the_token_is_refused_and_counted_out(args, leak: str) -> None:
    line = launch.launch(args, run=Podman(leak=leak), sleep=lambda s: None)
    assert line.startswith("tester=p1 findings=0 issued=2")
    events = os.listdir(args.findings_root / "pass-1" / "events")
    assert len(events) == 2 and all("candidate-refused" in e for e in events)


def test_ids_are_tester_scoped(args) -> None:
    line = launch.launch(args, run=Podman(), sleep=lambda s: None)
    ids = line.rsplit("ids=", 1)[1].split(",")
    assert all(i.startswith("p1-") for i in ids) and len(set(ids)) == 2


def test_the_launcher_refuses_to_run_as_root(args, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    node = Podman()
    with pytest.raises(SandboxError, match="root"):
        launch.launch(args, run=node, sleep=lambda s: None)
    assert node.calls == []


def test_a_second_pass_on_the_node_is_refused_before_anything_runs(args) -> None:
    node = Podman()
    with capacity.node_lock(args.run_root):
        with pytest.raises(SandboxError, match="another pass"):
            launch.launch(args, run=node, sleep=lambda s: None)
    assert node.calls == []


def test_a_context_file_for_another_tester_is_refused(args) -> None:
    args.tester = "p2"
    with pytest.raises(SandboxError, match="another tester"):
        launch.launch(args, run=Podman(), sleep=lambda s: None)
    assert not (args.run_root / "pass-1" / "p2").exists(), "a bad context leaves no half state"


@pytest.mark.parametrize("what", ["unreadable context", "missing brief"])
def test_a_bad_context_or_brief_creates_no_folder_for_the_tester(args, what: str) -> None:
    """B2: the inputs are checked before the tester folder or its inbox exist."""
    if what == "unreadable context":
        args.context.write_text("not = [toml")
    else:
        args.brief = "doc-walk"
        args.briefs = args.run_root.parent
    node = Podman()
    with pytest.raises((SandboxError, findings.ReaderError)):
        launch.launch(args, run=node, sleep=lambda s: None)
    assert not (args.run_root / "pass-1" / "p1").exists() and node.calls == []


def test_a_failing_stale_folder_does_not_stop_the_next_launch(args) -> None:
    """B2: a poisoned folder from an earlier pass is marked and the launch still runs."""
    stale = candidates.Paths(args.run_root, args.findings_root, "pass-1", "p0")
    stale.prepare()  # an inbox and no context file
    (stale.inbox / "p0-aaaaaa.toml").write_text("x")
    line = launch.launch(args, run=Podman(), sleep=lambda s: None)
    assert line.startswith("tester=p1 findings=2 issued=2 exit=ok")
    assert stale.inbox.exists() and (stale.tester_dir / "recovery-try-1").exists()


def test_the_brief_is_mounted_read_only_at_the_path_the_entry_is_given(args) -> None:
    node = Podman()
    launch.launch(args, run=node, sleep=lambda s: None)
    run = next(c for c in node.calls if c[:3] == ["podman", "run", "--rm"] and "--name" in c)
    brief = BRIEFS / "p1-solo-developer.md"
    assert f"{brief}:/opt/qa/briefs/p1-solo-developer.md:ro" in run
    assert run[run.index(IMAGE) + 1] == "/opt/qa/briefs/p1-solo-developer.md"


def test_p5_gets_the_bounded_volume_and_others_do_not(args) -> None:
    node = Podman()
    launch.launch(args, run=node, sleep=lambda s: None)
    assert not any("/fault:size=64m" in c for c in node.calls)
    args.brief = "p5-careless-user"
    args.pass_id = "pass-2"
    (args.run_root / "pass-2").mkdir(mode=0o700)
    for name in ("needles.txt", "refusal.json"):
        (args.run_root / "pass-2" / name).write_bytes(
            (args.run_root / "pass-1" / name).read_bytes()
        )
    (args.run_root / "pass-2").chmod(0o700)
    node5 = Podman()
    launch.launch(args, run=node5, sleep=lambda s: None)
    assert any("/fault:size=64m" in c for c in node5.calls)


def test_a_paused_tester_is_retried_after_the_wait_and_only_for_unpublished_ids(args) -> None:
    node = Podman()
    runs = {"n": 0}
    inner = node.default

    def default(cmd: list[str], kw: dict[str, object]) -> Result:
        got = inner(cmd, kw)
        if cmd[:3] == ["podman", "run", "--rm"] and "sha256sum" not in cmd:
            runs["n"] += 1
            if runs["n"] == 1:
                os.write(kw["stdout_fd"], b"usage limit reached")  # type: ignore[arg-type]
                return Result(1)
        return got

    node.default = default  # type: ignore[method-assign]
    sleeps: list[float] = []
    line = launch.launch(args, run=node, sleep=sleeps.append)
    assert runs["n"] == 2 and sleeps == [3600] and "findings=2" in line


def test_the_node_token_commands_use_the_ssh_rows(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    seen: list[list[str]] = []

    def run(cmd, **kw):
        seen.append(cmd)
        return Result(0)

    monkeypatch.setattr(launch, "run_command", run)
    monkeypatch.setattr(token, "read_token", lambda *a, **k: TOKEN)
    assert launch.main(["send-token", "qa-node"]) == 0
    assert launch.main(["remove-token", "qa-node"]) == 0
    assert [c[0] for c in seen] == ["ssh", "ssh"] and not any(TOKEN in " ".join(c) for c in seen)


def test_an_error_prints_a_fixed_message_and_exits_two(monkeypatch, capsys) -> None:
    def refuse(*a, **k):
        raise SandboxError("the token file mode is not 0600")

    monkeypatch.setattr(token, "read_token", refuse)
    assert launch.main(["send-token", "qa-node"]) == 2
    assert "0600" in capsys.readouterr().err
    monkeypatch.setattr(
        token, "read_token", lambda *a, **k: (_ for _ in ()).throw(OSError("/secret/path"))
    )
    assert launch.main(["send-token", "qa-node"]) == 2
    assert "secret" not in capsys.readouterr().err


def test_the_launcher_is_a_command_line_over_the_sandbox_package() -> None:
    text = (QA_SCRIPTS / "launch.py").read_text()
    assert len(text.splitlines()) <= 150 and "setup-testers" not in text
    tree = ast.parse(text)
    banned = {"open", "mkdir", "makedirs", "write_text", "write_bytes", "touch", "rmtree", "chmod"}
    called = {
        getattr(n.func, "id", getattr(n.func, "attr", ""))
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }
    assert not banned & called
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            assert (n.module or "").split(".")[0] != "decoy"


def test_only_argv_builds_container_guest_ssh_or_squid_commands() -> None:
    """The sentry for 10a.5: no other module spells a command family as a list or string head."""
    families = {"podman", "tart", "ssh", "squid"}
    for path in sorted((QA_SCRIPTS).rglob("*.py")):
        if path.name == "argv.py":
            continue
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n, ast.List) and n.elts:
                first = n.elts[0]
                assert not (isinstance(first, ast.Constant) and first.value in families), path
