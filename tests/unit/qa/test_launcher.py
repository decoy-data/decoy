"""AT-10 (launcher): the command line over fakes. No container starts.

The launcher takes the node lock, sweeps, makes a one-shot session, issues tester-scoped ids, runs
the lifecycle, sends every candidate through `findings.write` with the token as a needle and
prints counts and ids. The process exit code is the session result's.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import os
from pathlib import Path

import pytest
from scripts.qa import derived_ids, findings, launch, session_record, submission, sweep, tokenfile
from scripts.qa.sandbox import Result, SandboxError, candidates, result, session, token
from tests.unit.qa._paths import BRIEFS, QA_SCRIPTS
from tests.unit.qa.test_candidates import candidate_text
from tests.unit.qa.test_lifecycle import IMAGE, Node, module_sums

TOKEN = "tok-9f2c4e7a1b"


class Podman(Node):
    """Writes one clean finding per issued id into the mounted inbox, like a good tester."""

    def __init__(self, leak: str = "", capture: bytes = b"captured output with a value\n") -> None:
        super().__init__()
        self.leak, self.capture, self.code = leak, capture, 0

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
            os.write(kw["stdout_fd"], self.capture)  # type: ignore[arg-type]
            self.listed = ["abc123def456"]
            return Result(self.code)
        return super().default(cmd, kw)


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
    corpus = pass_dir / "corpus" / "single-csv-s"
    corpus.mkdir(parents=True)
    write_context(tmp_path / "ctx.toml", persona="P1")
    return argparse.Namespace(
        tester="p1", brief="p1-solo-developer", pass_id="pass-1", run_root=run_root,
        findings_root=tmp_path / "findings", context=tmp_path / "ctx.toml",
        image=IMAGE, bundle=tmp_path / "b", docs=tmp_path / "d", corpus=[corpus], evidence=None,
        dist=tmp_path / "dist", briefs=BRIEFS, ids=2, time_box=1,
    )  # fmt: skip


def write_context(
    path: Path, persona: str, tester: str = "p1", corpus_item: str = "single-csv-s"
) -> None:
    ctx = findings.HarnessContext(
        tester=tester, layer="L3", persona=persona, group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
        corpus_item=corpus_item,
    )  # fmt: skip
    path.write_bytes(ctx.dumps())


def go(args, node: Node | None = None):
    return launch.launch(args, run=node or Podman())


def test_a_run_publishes_every_candidate_and_prints_only_counts_and_ids(args) -> None:
    line, done = go(args)
    assert line.startswith(
        "tester=p1 findings=2 issued=2 refused=0 exit=ok session=s1 retry_after=0 ids=p1-"
    )
    assert "value" not in line and "captured" not in line and done.exit_code() == 0
    assert len(list((args.findings_root / "pass-1").glob("*.toml"))) == 2
    folder = args.run_root / "pass-1" / "testers" / "p1" / "s1"
    assert folder.joinpath("capture.log").read_bytes().startswith(b"captured")
    assert folder.joinpath("capture.log").stat().st_mode & 0o777 == 0o600
    assert not (folder / "inbox").exists() and (folder / "session.toml").is_file()
    assert (folder / "result.toml").read_bytes() == done.dumps()


@pytest.mark.parametrize("leak", ["qamark0042", TOKEN])
def test_a_candidate_with_a_needle_or_the_token_is_refused_and_counted_out(args, leak: str) -> None:
    line, _ = go(args, Podman(leak=leak))
    assert line.startswith("tester=p1 findings=0 issued=2 refused=2")
    events = [p.name for p in (args.findings_root / "pass-1" / "events").iterdir()]
    assert len(events) == 2 and all("candidate-refused" in e for e in events)


def test_ids_are_tester_scoped(args) -> None:
    line, _ = go(args)
    ids = line.rsplit("ids=", 1)[1].split(",")
    assert all(i.startswith("p1-") for i in ids) and len(set(ids)) == 2


def test_a_second_session_for_the_same_tester_succeeds_with_disjoint_ids(args) -> None:
    _, first = go(args)
    first_result = (args.run_root / "pass-1" / "testers" / "p1" / "s1" / "result.toml").read_bytes()
    second_line, second = go(args)
    assert "session=s2" in second_line and second.exit_code() == 0
    assert not set(first.ids) & set(second.ids)
    assert (
        args.run_root / "pass-1" / "testers" / "p1" / "s1" / "result.toml"
    ).read_bytes() == first_result
    assert len(list((args.findings_root / "pass-1").glob("*.toml"))) == 4


def test_the_launcher_refuses_to_run_as_root(args, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    node = Podman()
    with pytest.raises(SandboxError, match="root"):
        go(args, node)
    assert node.calls == []


def test_a_second_launch_with_another_run_root_is_refused_and_removes_nothing(
    args, tmp_path: Path
) -> None:
    """The node lock is per user, not per run root: the sweep must not kill a running tester."""
    other = argparse.Namespace(**{**vars(args), "run_root": tmp_path / "run2"})
    (tmp_path / "run2").mkdir(mode=0o700)
    second = Podman()
    outcome: list[str] = []
    first = Podman()
    inner = first.default

    def during_the_run(cmd: list[str], kw: dict[str, object]) -> Result:
        if cmd[:3] == ["podman", "run", "--rm"] and "sha256sum" not in cmd:
            try:
                go(other, second)
            except SandboxError as exc:
                outcome.append(str(exc))
        return inner(cmd, kw)

    first.default = during_the_run  # type: ignore[method-assign]
    go(args, first)
    assert outcome and "another launch" in outcome[0]
    assert second.calls == [], "the second launch ran no sweep and removed nothing"


def test_a_failing_sweep_refuses_the_launch_before_any_folder_is_made(args) -> None:
    node = Podman()
    node.hook = lambda cmd: Result(125) if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="launch is refused"):
        go(args, node)
    assert not (args.run_root / "pass-1" / "testers" / "p1").exists()


def test_a_context_file_for_another_tester_is_refused(args) -> None:
    args.tester = "p2"
    with pytest.raises(SandboxError, match="another tester"):
        go(args)
    assert not (args.run_root / "pass-1" / "testers" / "p2").exists(), (
        "a bad context leaves no half state"
    )


@pytest.mark.parametrize("what", ["unreadable context", "missing brief", "persona", "no dist"])
def test_a_bad_input_creates_no_folder_for_the_tester(args, what: str, tmp_path: Path) -> None:
    if what == "unreadable context":
        args.context.write_text("not = [toml")
    elif what == "missing brief":
        args.brief = "doc-walk"
        args.briefs = args.run_root.parent
    elif what == "persona":
        write_context(args.context, persona="P3")  # the brief is P1's
    else:
        args.dist = None
    node = Podman()
    with pytest.raises((SandboxError, findings.ReaderError)):
        go(args, node)
    assert not (args.run_root / "pass-1" / "testers" / "p1").exists() and node.calls == []


def test_the_brief_and_the_dist_are_mounted_read_only(args) -> None:
    node = Podman()
    go(args, node)
    run = next(c for c in node.calls if c[:3] == ["podman", "run", "--rm"] and "--name" in c)
    brief = BRIEFS / "p1-solo-developer.md"
    assert f"{brief}:/opt/qa/briefs/p1-solo-developer.md:ro" in run
    assert f"{args.dist}:/qa/dist:ro" in run and "QA_CLI_VERSION=1.0.0" in run
    assert run[run.index(IMAGE) + 1] == "/opt/qa/briefs/p1-solo-developer.md"


def test_p5_gets_the_bounded_volume_and_others_do_not(args, tmp_path: Path) -> None:
    node = Podman()
    go(args, node)
    assert not any("/fault:size=64m" in c for c in node.calls)
    args.brief = "p5-careless-user"
    write_context(args.context, persona="P5")
    node5 = Podman()
    go(args, node5)
    assert any("/fault:size=64m" in c for c in node5.calls)


def test_a_paused_tester_exits_nonzero_with_the_delay_and_is_never_retried(args, capsys) -> None:
    node = Podman(capture=b"usage limit reached|9999999999")  # a reset far in the future
    node.code = 1
    line, done = go(args, node)
    assert done.state == result.PAUSED and done.retry_after_seconds != 0
    assert f"retry_after={done.retry_after_seconds}" in line and "exit=paused" in line
    assert len(node.ran("podman", "run", "--rm")) == 2, "one image hash and one tester run only"


@pytest.mark.parametrize(
    ("state", "retry", "code"),
    [(result.OK, 0, 0), (result.PAUSED, 60, 3), (result.FAILED, 0, 1)],
)
def test_the_process_exit_code_is_the_session_results(
    monkeypatch: pytest.MonkeyPatch, capsys, state: str, retry: int, code: int
) -> None:
    done = result.SessionResult(state, 0, 0, (), retry)
    monkeypatch.setattr(launch, "launch", lambda args: ("line", done))
    argv = ["run", "p1", "--brief", "p1-solo-developer", "--pass", "pass-1", "--time-box", "120"]
    for flag in ("run-root", "findings-root", "context", "bundle", "docs"):
        argv += [f"--{flag}", "/x"]
    assert launch.main(argv) == code
    assert capsys.readouterr().out.strip() == "line"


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


def test_the_time_box_has_no_default_and_the_given_value_is_kept() -> None:
    base = [
        "run", "p1", "--brief", "p1-solo-developer", "--pass", "pass-1", "--run-root", "r",
        "--findings-root", "f", "--context", "c", "--bundle", "b", "--docs", "d",
    ]  # fmt: skip
    with pytest.raises(SystemExit) as info:
        launch._parser().parse_args(base)
    assert info.value.code == 2
    assert launch._parser().parse_args([*base, "--time-box", "120"]).time_box == 120


def test_a_token_file_refusal_exits_two_with_its_fixed_message(monkeypatch, capsys) -> None:
    def refuse(*a, **k):
        raise tokenfile.TokenError("the token file mode is not 0600")

    monkeypatch.setattr(token, "read_token", refuse)
    assert launch.main(["send-token", "qa-node"]) == 2
    assert "0600" in capsys.readouterr().err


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
    families = {"podman", "ssh"}
    for path in sorted((QA_SCRIPTS).rglob("*.py")):
        if path.name == "argv.py":
            continue
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n, ast.List) and n.elts:
                first = n.elts[0]
                assert not (isinstance(first, ast.Constant) and first.value in families), path


# AT-31: the checklist group in the context, and the session envelope ------------------------------


def context_with(tmp_path: Path, **over: str) -> findings.HarnessContext:
    base = dict(
        tester="p1", layer="L1", persona="", group="library", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
        checklist_group="LIB", corpus_item="single-csv-s",
    )  # fmt: skip
    return findings.HarnessContext(**{**base, **over})


def check(tmp_path: Path, **over: str) -> findings.HarnessContext:
    (tmp_path / "c.toml").write_bytes(context_with(tmp_path, **over).dumps())
    paths = session.Paths(tmp_path / "runs", "pass-1", "p1")
    return candidates.checked_context(paths, tmp_path / "c.toml")


def test_an_l1_context_with_a_checklist_group_that_maps_to_its_group_is_accepted(tmp_path) -> None:
    assert check(tmp_path).checklist_group == "LIB"


@pytest.mark.parametrize(
    "over",
    [
        {"checklist_group": ""},  # L1 needs one
        {"checklist_group": "SCAN"},  # maps to scan, not library
        {"checklist_group": "NOPE"},
        {"layer": "L2", "checklist_group": "LIB"},  # only L1 has one
        {"layer": "L3", "persona": "P1", "checklist_group": "LIB"},
    ],
)
def test_a_context_whose_checklist_group_does_not_fit_is_refused(tmp_path, over) -> None:
    with pytest.raises(SandboxError):
        check(tmp_path, **over)


def test_a_context_file_with_an_unknown_field_is_refused(tmp_path) -> None:
    text = context_with(tmp_path).dumps().decode() + 'extra = "x"\n'
    with pytest.raises(findings.ReaderError):
        findings.read_context(text)


def test_a_launch_writes_a_session_file_that_reloads_as_written(args) -> None:
    go(args)
    saved = (args.run_root / "pass-1" / "testers" / "p1" / "s1" / "session.toml").read_text()
    config = session.SessionConfig.loads(saved)
    assert config.dumps().decode() == saved and config.charter == "p1-solo-developer"


@pytest.mark.parametrize(
    "edit",
    [
        lambda t: t + 'extra = "x"\n',
        lambda t: t.replace("charter = ", "charter = 1\nold = "),
        lambda t: t.replace('charter = "p1-solo-developer"', 'charter = "P1 Solo/../"'),
        lambda t: t.replace("allowed = ", "allowed = 3\nold = "),
    ],
)
def test_a_session_file_with_an_unknown_or_malformed_member_is_refused(args, edit) -> None:
    go(args)
    saved = (args.run_root / "pass-1" / "testers" / "p1" / "s1" / "session.toml").read_text()
    with pytest.raises((SandboxError, findings.ReaderError)):
        session.SessionConfig.loads(edit(saved))


def test_the_longest_tester_id_launches_and_its_findings_reload(args) -> None:
    longest = "p" * derived_ids.TESTER_ID_MAX
    args.tester = longest
    write_context(args.context, persona="P1", tester=longest)
    line, done = go(args)
    assert done.exit_code() == 0 and f"tester={longest} findings=2" in line
    records = list((args.findings_root / "pass-1").glob("*.toml"))
    assert len(records) == 2 and all(r.stem.startswith(f"{longest}-") for r in records)
    assert all(submission.ID.fullmatch(r.stem) for r in records)  # every issued id fits the grammar
    args.tester = "p" * (derived_ids.TESTER_ID_MAX + 1)
    with pytest.raises(SandboxError):
        go(args)


def test_the_longest_tester_id_can_record_a_refusal_and_a_stall(args) -> None:
    """Every event id the launcher builds fits the grammar at the longest tester id."""
    longest = "p" * derived_ids.TESTER_ID_MAX
    args.tester = longest
    write_context(args.context, persona="P1", tester=longest)
    line, _ = go(args, Podman(leak="qamark0042"))
    assert "findings=0" in line and "refused=2" in line
    names = sorted(p.stem for p in (args.findings_root / "pass-1" / "events").glob("*.toml"))
    assert names == [f"{longest}-candidate-refused-{n}" for n in (1, 2)]
    assert all(submission.ID.fullmatch(n) for n in names)
    for event in derived_ids.EVENTS:
        assert submission.ID.fullmatch(derived_ids.event_id(longest, event, 9999))


def test_a_launch_mounts_only_the_pass_copy_of_the_testers_item(args) -> None:
    pass_dir = args.run_root / "pass-1"
    mine = pass_dir / "corpus" / "single-csv-s"
    other = pass_dir / "corpus" / "single-tsv-s"
    live = args.run_root.parent / "live" / "single-csv-s"  # the source folder, never mounted
    for folder in (other, live):
        folder.mkdir(parents=True)
    for bad in (other, live, mine.parent, None):
        args.corpus = [] if bad is None else [bad]
        with pytest.raises(SandboxError, match="corpus mount"):
            go(args)
    args.corpus = [mine, mine]
    with pytest.raises(SandboxError, match="corpus mount"):
        go(args)
    args.corpus = [mine]
    node = Podman()
    go(args, node)
    mounts = [c for cmd in node.calls for c in cmd if "/opt/qa/corpus/" in c]
    assert mounts == [f"{mine}:/opt/qa/corpus/single-csv-s:ro"]


def test_a_context_with_no_corpus_item_is_refused_even_for_the_corpus_folder(args) -> None:
    """No `""` default: an item-less context could mount `<pass>/corpus`, every item at once."""
    write_context(args.context, persona="P1", corpus_item="")
    args.corpus = [args.run_root / "pass-1" / "corpus"]
    with pytest.raises(SandboxError, match="no corpus item"):
        go(args)


def test_a_launch_binds_the_findings_folder_to_its_run_folder_and_a_second_run_folder_is_refused(
    args, tmp_path
) -> None:
    go(args)
    bound = args.findings_root / "pass-1" / ".run-pass-dir"
    run_pass = (args.run_root / "pass-1").resolve()
    assert bound.read_text().startswith(f"qa-pairing 1\nrun\n{run_pass}\n")
    assert (run_pass / session_record.PAIRED).read_bytes() == bound.read_bytes()
    other = tmp_path / "other-run"
    other.mkdir(mode=0o700)
    args.run_root = other
    with pytest.raises(SandboxError):
        go(args)  # the same findings folder, another run folder
