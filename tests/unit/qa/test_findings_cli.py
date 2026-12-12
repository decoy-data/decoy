"""AT-24: the findings command line, in its own module (`scripts/qa/findings_cli.py`).

These cases moved here from `test_findings.py` with the code. The helpers they share stay in that file.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from scripts.qa import findings, findings_cli, results, session_record, sweep
from scripts.qa.sandbox import candidates
from scripts.qa.sweep import read_needles
from tests.unit.qa.results._world import L1, PAGE, PASS, TOKEN, World, toml_text
from tests.unit.qa.test_findings import (
    NEEDLES,
    REFUSAL,
    _cli,
    _cli_write,
    _script,
    bug,
    put,
    record,
    run_pass,
)


def test_the_slack_status_is_posted_skipped_or_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QA_SLACK_SCRIPT", raising=False)
    assert findings_cli._slack("x").startswith("skipped")
    for name, code in (("ok.sh", 0), ("bad.sh", 1)):
        script = tmp_path / name
        script.write_text(f"#!/bin/sh\nexit {code}\n")
        script.chmod(0o700)
    monkeypatch.setenv("QA_SLACK_SCRIPT", str(tmp_path / "ok.sh"))
    assert findings_cli._slack("x") == "posted"
    monkeypatch.setenv("QA_SLACK_SCRIPT", str(tmp_path / "bad.sh"))
    assert findings_cli._slack("x") == "failed"
    monkeypatch.setenv("QA_SLACK_SCRIPT", str(tmp_path / "missing"))
    assert findings_cli._slack("x") == "failed"


def test_publish_without_a_slack_script_fails_unless_no_slack_is_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    monkeypatch.delenv("QA_SLACK_SCRIPT", raising=False)
    assert _cli(tmp_path) == 1
    assert not (tmp_path / "rec").exists()  # refused before any record was written
    assert _cli(tmp_path, "--no-slack") == 0


def test_a_failed_post_exits_nonzero_and_a_rerun_posts_again_without_rewriting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    monkeypatch.setenv("QA_SLACK_SCRIPT", str(_script(tmp_path, 1)))
    assert _cli(tmp_path) == 1
    [record_file] = (tmp_path / "rec").iterdir()
    before = record_file.stat().st_ino, record_file.read_bytes()
    monkeypatch.setenv("QA_SLACK_SCRIPT", str(_script(tmp_path, 0)))
    assert _cli(tmp_path) == 0
    assert (record_file.stat().st_ino, record_file.read_bytes()) == before


def test_the_cli_exits_2_when_the_input_sets_are_empty(tmp_path: Path) -> None:
    (run_pass(tmp_path) / "needles.txt").write_text("\n")
    (run_pass(tmp_path) / "refusal.json").write_text(sweep.RefusalSet.build([]).dumps())
    args = ["publish", "--root", str(tmp_path), "--pass", "pass-1", "--no-slack"]
    args += ["--pass-dir", str(run_pass(tmp_path))]
    assert findings_cli.main(args) == 2


def test_duplicate_or_malformed_artifact_arguments_are_refused_by_the_cli(tmp_path: Path) -> None:
    base = _cli_write(tmp_path)
    (tmp_path / "x").write_text("one")
    x = str(tmp_path / "x")
    assert (
        findings_cli.main([*base, "--artifact", f"repro.sh={x}", "--artifact", f"repro.sh={x}"])
        == 1
    )
    assert findings_cli.main([*base, "--artifact", "nameonly"]) == 1
    assert findings_cli.main([*base, "--artifact", f"a.txt={x}"]) == 1  # not an allowed suffix
    assert not (tmp_path / "root").exists()


def test_the_cli_write_needs_a_context_file_outside_the_tester_folders(tmp_path: Path) -> None:
    assert findings_cli.main(_cli_write(tmp_path, context=False)) == 1
    base = _cli_write(tmp_path)
    inside = tmp_path / "inbox" / "context.toml"
    inside.write_bytes(Path(base[base.index("--context") + 1]).read_bytes())
    argv = [*base[:-1], str(inside)]
    assert findings_cli.main(argv) == 1  # a context the tester could have written
    assert not (tmp_path / "root").exists()
    assert findings_cli.main(base) == 0


def test_a_candidate_that_sets_a_structural_field_is_refused_and_context_fills_the_value(
    tmp_path: Path,
) -> None:
    for field, value in (("group", "CA"), ("cli_version", "1.0.0"), ("platform", "linux-x86_64")):
        candidate = {k: v for k, v in record().items() if k not in findings.CONTEXT_FIELDS}
        context = findings.HarnessContext(
            tester="t1", **{k: str(record()[k]) for k in findings.CONTEXT_FIELDS}
        )
        with pytest.raises(findings.Refused, match="only the harness"):
            findings.write(
                tmp_path, "pass-1", {**candidate, field: value}, NEEDLES, REFUSAL, context=context
            )
        assert not (tmp_path / "pass-1").exists()
        # through the CLI the candidate file is refused as a file with an undefined field
        argv = _cli_write(tmp_path / field)
        rec = Path(argv[argv.index("--record") + 1])
        rec.write_bytes(rec.read_bytes() + f'{field} = "{value}"\n'.encode())
        assert findings_cli.main(argv) == 1
    published = put(tmp_path, record())
    assert findings.read_record(published.read_text())["group"] == "run"


def test_the_tester_in_the_context_scopes_every_id(tmp_path: Path) -> None:
    base = _cli_write(tmp_path)
    ctx = Path(base[base.index("--context") + 1])
    ctx.write_text(ctx.read_text().replace('tester = "t1"', 'tester = "t2"'))
    assert findings_cli.main(base) == 1  # the record's id is t1's
    assert not (tmp_path / "root").exists()
    ctx.write_text(ctx.read_text().replace('tester = "t2"', 'tester = ""'))
    assert findings_cli.main(base) == 1
    ctx.write_text(ctx.read_text().replace('tester = ""', 'tester = "t1"'))
    assert findings_cli.main(base) == 0


def test_the_cli_refuses_a_symlinked_or_oversize_input_and_accepts_a_bug_with_a_repro(
    tmp_path: Path,
) -> None:
    base = _cli_write(tmp_path, full=bug())
    real = tmp_path / "real.sh"
    real.write_text("decoy run\n")
    link = tmp_path / "link.sh"
    link.symlink_to(real)
    assert findings_cli.main([*base, "--artifact", f"repro.sh={link}"]) == 1
    big = tmp_path / "big.sh"
    big.write_bytes(b"x" * 32769)
    assert findings_cli.main([*base, "--artifact", f"repro.sh={big}"]) == 1
    assert not (tmp_path / "root").exists()
    assert findings_cli.main([*base, "--artifact", f"repro.sh={real}"]) == 0
    assert (tmp_path / "root" / "pass-1" / "t1-001.repro.sh").read_text() == "decoy run\n"


# AT-29 and the triage actions (S3b): a real pass, real sessions, a separate findings root. ------
# The refusal set holds `1` and `0`, so a check that scanned a typed field would refuse everything.


def _argv(world: World, action: str, *extra: str, run: bool = True) -> list[str]:
    args = [action, "--root", str(world.findings_root), "--pass", PASS]
    args += ["--pass-dir", str(world.folder)]
    return [*args, *(["--run-root", str(world.run)] if run else []), *extra]


def _run(world: World, capsys, action: str, *extra: str) -> tuple[int, str, str]:
    code = findings_cli.main(_argv(world, action, *extra, run=action == "check"))
    out = capsys.readouterr()
    return code, out.out, out.err


def _everything(world: World):
    """One session with one finding of each kind and a sheet that links the bug."""
    sess = world.session(L1, n=6)
    ids = iter(sess.ids)
    bug_id, use_id, doc_id, perf_id, sheet_id = (next(ids) for _ in range(5))
    usability = findings._render(
        {"id": use_id, "kind": "usability", "command": "decoy run shop", "config": "values removed",
         "expected": f"{PAGE}:1", "actual": "the output was unclear"}
    )  # fmt: skip
    docs = findings._render(
        {
            "id": doc_id,
            "kind": "docs",
            "command": "decoy run shop",
            "doc": f"{PAGE}:1",
            "actual": "a step is missing",
        }
    )
    perf = findings._render(
        {"id": perf_id, "kind": "performance", "command": "decoy run shop", "route": "native", "tier": "S", "wall_seconds": 1.5,
         "peak_rss_mib": 100, "felt_slow": False}
    )  # fmt: skip
    files = {
        **sess.bug(bug_id),
        f"{use_id}.toml": usability,
        f"{doc_id}.toml": docs,
        f"{perf_id}.toml": perf,
    }
    files.update(
        sess.sheet(sheet_id, {"LIB-01": "pass", "LIB-02": ("fail", bug_id), "LIB-04": "blocked"})
    )
    assert sess.publish(files).published == 5
    return sess, bug_id, sheet_id


def test_check_passes_a_good_record_of_each_kind_and_a_good_sheet(tmp_path, capsys) -> None:
    world = World(tmp_path)
    _everything(world)
    assert _run(world, capsys, "check") == (0, "", "")


def test_check_names_the_id_and_the_field_of_a_planted_scalar_and_never_the_value(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    sess, bug_id, _ = _everything(world)
    stored = sess.folder / f"{bug_id}.toml"
    stored.write_text(
        stored.read_text().replace("the command reported an internal error", "row for Zelda Quinn")
    )
    code, out, err = _run(world, capsys, "check")
    assert code == 1 and out == "" and bug_id in err and "actual" in err and "Zelda" not in err
    assert [p.name for p in (sess.folder / "events").iterdir()] == ["l1-lib-publish-hit-1.toml"]
    code, out, err = _run(world, capsys, "show", "--id", bug_id)
    assert code == 2 and out == "" and "Zelda" not in err  # nothing is printed from a bad record


def test_check_refuses_a_needle_in_a_structural_field_and_in_a_sheet(tmp_path, capsys) -> None:
    world = World(tmp_path)
    sess, bug_id, sheet_id = _everything(world)
    record = sess.folder / f"{bug_id}.toml"
    record.write_text(
        record.read_text().replace('cli_version = "1.0.0"', 'cli_version = "qamark0042"')
    )
    sheet = sess.folder / "results" / f"{sheet_id}.results.toml"
    needle = (world.folder / "needles.txt").read_text().split()[0]
    sheet.write_text(sheet.read_text() + f"# {needle}\n")
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and f"{bug_id}: cli_version" in err and f"{sheet_id}:" in err
    assert needle not in err
    assert len(list((sess.folder / "events").iterdir())) == 2  # one publish-hit for each


def _verdicts(world: World, root: Path, actual: str) -> tuple[bool, bool]:
    """Whether `findings.write` and `findings.check_record` accept one record: (write, check)."""
    needles = (b"qamark0042",)
    docs = world.folder / findings.DOCS_SNAPSHOT
    ctx = findings.read_context((world.folder / "contexts" / f"{L1}.toml").read_text())
    cand = {
        "id": f"{L1}-00000000aaaa", "kind": "usability", "command": "decoy run shop",
        "config": "values removed", "expected": f"{PAGE}:1", "actual": actual,
    }  # fmt: skip
    try:
        findings.write(root, PASS, cand, needles, world.refusal, context=ctx, docs=docs)
        wrote = True
    except findings.Refused:
        wrote = False
    try:
        findings.check_record({**cand, **ctx.fields()}, needles, world.refusal, docs, tester=L1)
        checked = True
    except findings.Refused:
        checked = False
    return wrote, checked


def test_check_and_write_give_the_same_verdict_for_one_record(tmp_path) -> None:
    world = World(tmp_path)
    assert _verdicts(world, tmp_path / "w1", "the output differs") == (True, True)
    assert _verdicts(world, tmp_path / "w2", "row for Zelda Quinn") == (False, False)


def _triage_all(world: World, *ids: str) -> None:
    for ident in ids:
        findings.write_triage(world.findings_root, PASS, ident, "v1")


def test_a_sheet_links_only_its_own_sessions_findings_at_intake_check_and_publish(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    a, b = world.session(L1), world.session(L1)
    a_bug, b_bug, b_sheet, b_other = a.ids[0], b.ids[0], b.ids[1], b.ids[2]
    assert a.publish(a.bug(a_bug)).published == 1 and b.publish(b.bug(b_bug)).published == 1
    assert b.publish(b.sheet(b_sheet, {"LIB-01": ("fail", b_bug)})).published == 1
    assert _run(world, capsys, "check")[0] == 0
    _triage_all(world, a_bug, b_bug)
    rec = tmp_path / "rec"
    assert (
        findings_cli.main(
            [*_argv(world, "publish", run=False), "--no-slack", "--records-dir", str(rec)]
        )
        == 0
    )
    capsys.readouterr()
    # intake refuses the link to the other session's finding
    assert b.publish(b.sheet(b_other, {"LIB-02": ("fail", a_bug)})).refused == 1
    # a stored sheet whose only change is that link is refused by check and publish
    stored = b.folder / "results" / f"{b_sheet}.results.toml"
    stored.write_text(stored.read_text().replace(b_bug, a_bug))
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and b_sheet in err
    shutil.rmtree(rec)
    pub = [*_argv(world, "publish", run=False), "--no-slack", "--records-dir", str(rec)]
    assert findings_cli.main(pub) == 1 and not rec.exists()


def test_a_sheet_with_no_unique_saved_owner_is_refused_by_check_and_publish(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    sess = world.session(L1)
    ghost = f"{L1}-0000000000ff"  # never issued to any session
    results_dir = sess.folder / "results"
    scope = results.Scope(ghost, L1, "L1", "library", "LIB", frozenset({"LIB-01"}), frozenset())
    results.write(world.findings_root, PASS, toml_text({"LIB-01": "pass"}), scope, (b"qamark0042",))
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and ghost in err and "owner" in err and results_dir.is_dir()
    pub = [
        *_argv(world, "publish", run=False),
        "--no-slack",
        "--records-dir",
        str(tmp_path / "rec"),
    ]
    assert findings_cli.main(pub) == 2 and not (tmp_path / "rec").exists()  # no owner: refused


def test_a_session_saved_before_sheets_existed_refuses_them_while_a_newer_one_accepts(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    old, new = world.session(L1), world.session(L1)
    envelope = session_record.SessionConfig(
        old.config.charter,
        old.config.findings_root,
        tuple(old.ids),
        ("finding",),
        old.config.context,
    )  # the envelope #617 saved: findings only
    old.session.config.write_bytes(envelope.dumps())
    old_pub = candidates.Publisher.load(old.session, TOKEN)
    ident = old.ids[0]
    assert candidates.publish(old_pub, old.sheet(ident, {"LIB-01": "pass"})) == candidates.Counts(
        0, 1
    )
    assert new.publish(new.sheet(new.ids[0], {"LIB-01": "pass"})).published == 1
    assert _run(world, capsys, "check")[0] == 0  # the old envelope still loads
    scope = results.Scope(ident, L1, "L1", "library", "LIB", frozenset({"LIB-01"}), frozenset())
    results.write(world.findings_root, PASS, toml_text({"LIB-01": "pass"}), scope, (b"qamark0042",))
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and ident in err  # a sheet planted under the old session's id


def _pair(tmp_path: Path, *, b_has_sessions: bool = True):
    a, b = World(tmp_path / "a"), World(tmp_path / "b")
    sess = a.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    if b_has_sessions:
        b.session(L1)
    record = sess.folder / f"{sess.ids[0]}.toml"
    record.write_text(
        record.read_text().replace(
            "the command reported an internal error", "a Zebulon Quill value"
        )
    )
    return a, b, sess.ids[0]


@pytest.mark.parametrize(("unbind", "b_sessions"), [(False, True), (True, True), (True, False)])
def test_findings_of_one_run_are_never_read_with_another_runs_scan_inputs(
    tmp_path, capsys, unbind: bool, b_sessions: bool
) -> None:
    """The last case is a freshly initialized run B: no `testers/` folder, so no owner to find."""
    a, b, ident = _pair(tmp_path, b_has_sessions=b_sessions)
    if unbind:  # a legacy folder: the owners in run B are the only thing left to check
        (a.findings_root / PASS / session_record.BINDING).unlink()
    mixed = World.__new__(World)
    mixed.__dict__.update({**b.__dict__, "findings_root": a.findings_root})  # A's findings, B's run
    rec = tmp_path / "rec"
    for action, extra in (
        ("show", ["--id", ident]),
        ("check", []),
        ("publish", ["--no-slack", "--records-dir", str(rec)]),
    ):
        code = findings_cli.main(_argv(mixed, action, *extra, run=action == "check"))
        out = capsys.readouterr()
        assert code != 0 and out.out == "" and "Zebulon" not in out.err and "Quill" not in out.err
    assert not rec.exists() and not (a.findings_root / PASS / "events").exists()


def test_the_correctly_paired_clean_controls_pass(tmp_path, capsys) -> None:
    a, b, ident = _pair(tmp_path)
    assert _run(b, capsys, "check") == (0, "", "")  # run B holds a session and no findings
    record = a.findings_root / PASS / f"{ident}.toml"
    record.write_text(record.read_text().replace("a Zebulon Quill value", "the output differs"))
    assert _run(a, capsys, "check") == (0, "", "")
    assert _run(a, capsys, "show", "--id", ident)[0] == 0


def test_list_prints_ids_kinds_and_states_and_triage_then_publish_succeeds(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    _, bug_id, _ = _everything(world)
    code, out, _ = _run(world, capsys, "list")
    rows = sorted(out.splitlines())
    assert code == 0 and len(rows) == 4 and f"{bug_id} bug untriaged" in rows
    for row in rows:
        ident = row.split()[0]
        assert _run(world, capsys, "triage", "--id", ident, "--verdict", "v1")[0] == 0
    assert f"{bug_id} bug v1" in _run(world, capsys, "list")[1]
    pub = [
        *_argv(world, "publish", run=False),
        "--no-slack",
        "--records-dir",
        str(tmp_path / "rec"),
    ]
    assert findings_cli.main(pub) == 0
    text = next((tmp_path / "rec").iterdir()).read_text()
    assert "Coverage LIB (l1-lib): 1 pass, 1 fail, 1 blocked, 7 not-run" in text


def test_show_renders_a_clean_record_and_an_unknown_id_or_verdict_is_refused(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    _, bug_id, _ = _everything(world)
    code, out, _ = _run(world, capsys, "show", "--id", bug_id)
    assert code == 0 and "kind = 'bug'" in out and "checklist_group = 'LIB'" in out
    code, out, err = _run(world, capsys, "show", "--id", "l1-lib-0000000000aa")
    assert code == 2 and out == "" and "no finding record" in err
    assert _run(world, capsys, "triage", "--id", bug_id, "--verdict", "great")[0] == 2
    assert _run(world, capsys, "triage", "--id", "l1-lib-0000000000aa", "--verdict", "v1")[0] == 2


def test_a_run_folder_with_sessions_and_no_binding_refuses_a_record_that_has_no_owner(
    tmp_path, capsys
) -> None:
    """The standalone-pass rule ends where a session exists: then every record needs its owner."""
    world = World(tmp_path)
    sess, bug_id, _ = _everything(world)
    (sess.folder / session_record.BINDING).unlink()  # a findings folder from before the binding
    assert _run(world, capsys, "check") == (0, "", "")  # every record has its saved owner
    stray = sess.folder / "l1-lib-0000000000ff.toml"
    stray.write_bytes((sess.folder / f"{bug_id}.toml").read_bytes())  # an id no session was issued
    for action, extra in (("show", ["--id", bug_id]), ("check", []), ("publish", ["--no-slack"])):
        code = findings_cli.main(_argv(world, action, *extra, run=action == "check"))
        out = capsys.readouterr()
        assert code != 0 and out.out == "" and "owner" in out.err
    assert not (sess.folder / session_record.BINDING).exists()  # a read never makes the binding


def _write_standalone(world: World, ident: str, **over: object) -> Path:
    """A finding written the way `findings write` does: the store is marked before the commit."""
    ctx = findings.read_context((world.folder / "contexts" / f"{L1}.toml").read_text())
    cand = {
        "id": ident, "kind": "usability", "command": "decoy run shop", "config": "values removed",
        "expected": f"{PAGE}:1", "actual": "the output was unclear",
    } | over  # fmt: skip
    needles = tuple(read_needles((world.folder / "needles.txt").read_text()))
    return findings.write(
        world.findings_root, PASS, cand, needles, world.refusal, context=ctx,
        docs=world.folder / findings.DOCS_SNAPSHOT,
        before_commit=lambda: session_record.bind(world.findings_root, world.folder, standalone=True),
    )  # fmt: skip


def test_a_standalone_store_is_marked_and_its_records_are_read_without_any_session(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    shutil.rmtree(world.folder / "testers", ignore_errors=True)
    _write_standalone(world, f"{L1}-0000000000aa")
    marker = world.findings_root / PASS / session_record.BINDING
    assert marker.read_text() == f"standalone {world.folder.resolve()}"
    code, out, _ = _run(world, capsys, "show", "--id", f"{L1}-0000000000aa")
    assert code == 0 and "kind = 'usability'" in out
    assert _run(world, capsys, "check") == (0, "", "")


def test_a_root_that_does_not_exist_or_has_no_store_is_refused_not_reported_empty(
    tmp_path, capsys
) -> None:
    """Item 2: a mistyped `--root` must never give a clean check or an empty pass report."""
    world = World(tmp_path)
    sess = world.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    real = world.findings_root
    world.findings_root = tmp_path / "typo"
    rec = tmp_path / "rec"
    assert _run(world, capsys, "check")[0] == 2
    pub = [*_argv(world, "publish", run=False), "--no-slack", "--records-dir", str(rec)]
    assert findings_cli.main(pub) == 2 and not rec.exists()
    assert not world.findings_root.exists()
    (tmp_path / "typo" / PASS).mkdir(parents=True)  # a folder, but no marker and no records
    assert _run(world, capsys, "check")[0] == 2 and findings_cli.main(pub) == 2
    capsys.readouterr()
    world.findings_root = real
    findings.write_triage(real, PASS, sess.ids[0], "v1")
    assert _run(world, capsys, "check") == (0, "", "")  # the real, bound store passes


def test_a_bound_empty_pass_still_checks_clean_and_publishes_an_empty_report(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    world.session(L1)  # binds the store; no finding yet
    assert _run(world, capsys, "check") == (0, "", "")
    pub = [
        *_argv(world, "publish", run=False),
        "--no-slack",
        "--records-dir",
        str(tmp_path / "rec"),
    ]
    assert findings_cli.main(pub) == 0


def test_a_standalone_write_onto_an_unmarked_populated_store_is_refused_before_it_commits(
    tmp_path, capsys
) -> None:
    """Item 3: nothing is stored, so a retry meets no occupied id and later reads still pass."""
    world = World(tmp_path)
    sess = world.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    (sess.folder / session_record.BINDING).unlink()  # a legacy store: every record has its owner
    before = sorted(p.name for p in sess.folder.iterdir())
    with pytest.raises(session_record.SessionRecordError, match="cannot start standalone"):
        _write_standalone(world, f"{L1}-0000000000bb")
    assert sorted(p.name for p in sess.folder.iterdir()) == before
    assert _run(world, capsys, "check") == (0, "", "")


def test_check_refuses_what_publish_refuses_a_bug_without_its_repro(tmp_path, capsys) -> None:
    """Item 4: no sheet links the bug, and `check` still refuses the incomplete bundle."""
    world = World(tmp_path)
    sess = world.session(L1)
    bug_id = sess.ids[0]
    assert sess.publish(sess.bug(bug_id)).published == 1
    (sess.folder / f"{bug_id}.repro.sh").unlink()
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and bug_id in err and "repro" in err
    findings.write_triage(world.findings_root, PASS, bug_id, "v1")
    pub = [
        *_argv(world, "publish", run=False),
        "--no-slack",
        "--records-dir",
        str(tmp_path / "rec"),
    ]
    assert findings_cli.main(pub) == 1 and not (tmp_path / "rec").exists()


def test_check_refuses_a_repro_on_a_kind_that_forbids_one_and_an_oversize_repro(
    tmp_path, capsys
) -> None:
    world = World(tmp_path)
    sess = world.session(L1)
    use_id, bug_id = sess.ids[:2]
    _write_via_intake = sess.publish(sess.bug(bug_id))
    assert _write_via_intake.published == 1
    usability = findings._render(
        {"id": use_id, "kind": "usability", "command": "decoy run shop", "config": "values removed",
         "expected": f"{PAGE}:1", "actual": "the output was unclear"}
    )  # fmt: skip
    assert sess.publish({f"{use_id}.toml": usability}).published == 1
    (sess.folder / f"{use_id}.repro.sh").write_text("decoy run shop\n")  # clean, but not allowed
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and use_id in err and bug_id not in err
    (sess.folder / f"{use_id}.repro.sh").unlink()
    (sess.folder / f"{bug_id}.repro.sh").write_bytes(b"x" * (32 * 1024 + 1))
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and bug_id in err and "size" in err


def test_check_finds_a_needle_that_sits_in_a_toml_comment(tmp_path, capsys) -> None:
    """Item 5: a comment is not a field, so only the original bytes show it."""
    world = World(tmp_path)
    sess, bug_id, _ = _everything(world)
    needle = (world.folder / "needles.txt").read_text().split()[0]  # a real pass needle
    stored = sess.folder / f"{bug_id}.toml"
    stored.write_text(stored.read_text() + f"# {needle}\n")
    code, _, err = _run(world, capsys, "check")
    assert code == 1 and bug_id in err and needle not in err
    findings.write_triage(world.findings_root, PASS, bug_id, "v1")
    code, out, _ = _run(world, capsys, "show", "--id", bug_id)
    assert code == 2 and out == ""


def test_a_historical_l1_record_without_a_checklist_group_is_read_and_checked(
    tmp_path, capsys
) -> None:
    """Item 6: the reader allows it, so `show` and `check` do too; a new write still stamps it."""
    world = World(tmp_path)
    sess, bug_id, _ = _everything(world)
    for ident in sess.ids[:4]:
        stored = sess.folder / f"{ident}.toml"
        stored.write_text(stored.read_text().replace('checklist_group = "LIB"\n', ""))
    assert _run(world, capsys, "check") == (0, "", "")
    code, out, _ = _run(world, capsys, "show", "--id", bug_id)
    assert code == 0 and "checklist_group" not in out
    old = findings.read_record((sess.folder / f"{bug_id}.toml").read_text())
    with pytest.raises(findings.Refused, match="checklist_group"):  # a new write must stamp it
        findings.check_record(old, (b"qamark0042",), world.refusal, world.folder / "docs-snapshot")
