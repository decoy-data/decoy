"""AT-24: the findings command line, in its own module (`scripts/qa/findings_cli.py`).

These cases moved here from `test_findings.py` with the code. The helpers they share stay in that file.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.qa import findings, findings_cli, sweep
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
