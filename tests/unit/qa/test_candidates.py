"""AT-10 (host candidate step) and AT-17 (module copies): real files, the real `findings.write`.

Every candidate goes through the one choke point with the token as an in-memory needle. A refused
one is an event and is kept node-local; it is never published.
"""

from __future__ import annotations

import datetime
import os
from pathlib import Path

import pytest
from scripts.qa import findings, sweep
from scripts.qa.sandbox import SandboxError, candidates, check_module_copies

TOKEN = "tok-9f2c4e7a1b"
NEEDLE = "qamark0042"
TESTER = "p1"
PASS = "pass-1"


def candidate_text(**over: object) -> str:
    rec = {
        "id": "p1-aaaaaa", "kind": "usability", "command": "decoy run shop",
        "config": "values removed", "expected": "docs/cli-reference.md:108",
        "actual": "output differs", "exit": 1,
    } | over  # fmt: skip
    return findings._render(rec).decode()


class Env:
    def __init__(self, tmp: Path, *, inbox: bool = True) -> None:
        run = tmp / "run"
        run.mkdir(mode=0o700)
        run.chmod(0o700)
        self.paths = candidates.Paths(run, tmp / "findings", PASS, TESTER)
        self.paths.prepare(inbox=inbox)
        (self.paths.pass_dir / "needles.txt").write_text(f"{NEEDLE}\n")
        refusal = sweep.RefusalSet.build(["Zelda Quinn", datetime.date(2020, 1, 2)])
        (self.paths.pass_dir / "refusal.json").write_text(refusal.dumps())
        ctx = findings.HarnessContext(
            tester=TESTER, layer="L1", persona="", group="run", platform="linux-x86_64",
            cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab", corpus_item="single-csv-s",
        )  # fmt: skip
        self.paths.context.write_bytes(ctx.dumps())
        self.ids = ["p1-aaaaaa", "p1-bbbbbb"]
        for i in self.ids:
            (self.paths.issued / i).write_text("")
        self.pub = candidates.Publisher.load(self.paths, TOKEN)

    def events(self) -> list[str]:
        folder = self.paths.findings_root / PASS / "events"
        return sorted(os.listdir(folder)) if folder.exists() else []

    def published(self) -> list[str]:
        folder = self.paths.findings_root / PASS
        return (
            sorted(n for n in os.listdir(folder) if n.endswith(".toml")) if folder.exists() else []
        )


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_a_clean_finding_is_published_through_findings_write(env: Env) -> None:
    files = {"p1-aaaaaa.toml": candidate_text().encode()}
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 0)
    assert env.published() == ["p1-aaaaaa.toml"] and env.events() == []


@pytest.mark.parametrize("planted", [NEEDLE, TOKEN, "Zelda Quinn"])
def test_a_needle_the_token_or_a_refusal_scalar_is_refused_and_not_published(
    env: Env, planted: str
) -> None:
    files = {"p1-aaaaaa.toml": candidate_text(actual=f"saw {planted} here").encode()}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    assert env.published() == []
    assert env.events() == ["p1-candidate-refused-1.toml"]
    kept = env.paths.refused / "p1-aaaaaa.toml"
    assert kept.is_file() and kept.stat().st_mode & 0o777 == 0o600


def test_the_token_in_a_repro_script_is_refused(env: Env) -> None:
    rec = candidate_text(kind="bug", signature="exit-1-crash")
    files = {
        "p1-aaaaaa.toml": rec.encode(),
        "p1-aaaaaa.repro.sh": f"curl -H {TOKEN}\n".encode(),
    }
    assert candidates.publish(env.pub, files).refused == 1
    assert env.published() == []


def test_a_finding_with_a_repro_publishes_both_files(env: Env) -> None:
    rec = candidate_text(kind="bug", signature="exit-1-crash")
    files = {"p1-aaaaaa.toml": rec.encode(), "p1-aaaaaa.repro.sh": b"decoy run shop\n"}
    assert candidates.publish(env.pub, files).published == 1
    assert (env.paths.findings_root / PASS / "p1-aaaaaa.repro.sh").is_file()


def test_a_workflow_only_candidate_is_stored_under_workflows_and_never_as_a_finding(
    env: Env,
) -> None:
    files = {"p1-aaaaaa.workflow.yml": b"name: ci\non: push\n"}
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 0)
    assert (env.paths.pass_dir / "workflows" / "p1-aaaaaa.workflow.yml").is_file()
    assert env.published() == [] and not (env.paths.findings_root / PASS / "workflows").exists()


@pytest.mark.parametrize("planted", [NEEDLE, TOKEN])
def test_a_workflow_holding_a_needle_or_the_token_is_refused(env: Env, planted: str) -> None:
    files = {"p1-aaaaaa.workflow.yml": f"run: echo {planted}\n".encode()}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    assert not (env.paths.pass_dir / "workflows").exists()


def test_a_workflow_id_that_also_carries_a_record_is_refused(env: Env) -> None:
    files = {
        "p1-aaaaaa.workflow.yml": b"name: ci\n",
        "p1-aaaaaa.toml": candidate_text().encode(),
    }
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    assert env.published() == []


def test_a_file_for_an_id_that_was_not_issued_is_refused(env: Env) -> None:
    files = {"p1-zzzzzz.toml": candidate_text(id="p1-zzzzzz").encode(), "notes.txt": b"x"}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 2)
    assert len(env.events()) == 2


def test_an_unreadable_record_and_an_oversize_file_are_refused(env: Env) -> None:
    files = {"p1-aaaaaa.toml": b"not = [toml", "p1-bbbbbb.toml": b"x" * (64 * 1024 + 1)}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 2)


def test_a_rerun_with_the_same_record_completes_and_a_changed_one_is_refused(env: Env) -> None:
    files = {"p1-aaaaaa.toml": candidate_text().encode()}
    assert candidates.publish(env.pub, files).published == 1
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 0)
    changed = {"p1-aaaaaa.toml": candidate_text(actual="something else").encode()}
    assert candidates.publish(env.pub, changed) == candidates.Counts(0, 1)


def test_skipped_entries_each_make_one_refused_event(env: Env) -> None:
    assert candidates.publish(env.pub, {}, skipped=2) == candidates.Counts(0, 2)
    assert env.events() == ["p1-candidate-refused-1.toml", "p1-candidate-refused-2.toml"]


def test_the_inbox_reader_skips_links_and_folders_and_keeps_regular_files(env: Env) -> None:
    inbox = env.paths.inbox
    (inbox / "p1-aaaaaa.toml").write_text("ok")
    (inbox / "link.toml").symlink_to("/etc/hostname")
    (inbox / "sub").mkdir()
    files, skipped = candidates.read_inbox(inbox)
    assert files == {"p1-aaaaaa.toml": b"ok"} and skipped == 2


def test_an_inbox_listing_error_stops_the_step_and_keeps_the_inbox(env: Env) -> None:
    env.paths.inbox.rmdir()
    with pytest.raises(SandboxError, match="listed"):
        candidates.read_inbox(env.paths.inbox)


def test_removing_the_inbox_removes_links_without_following_them(env: Env, tmp_path: Path) -> None:
    target = tmp_path / "keep.txt"
    target.write_text("keep")
    (env.paths.inbox / "l").symlink_to(target)
    (env.paths.inbox / "d").mkdir()
    (env.paths.inbox / "d" / "f").write_text("x")
    candidates.remove_tree(env.paths.inbox)
    assert not env.paths.inbox.exists() and target.read_text() == "keep"


def test_ids_are_tester_scoped_opaque_unique_and_retried_on_collision(env: Env) -> None:
    tokens = iter(["cccc", "cccc", "dddd"])
    ids = candidates.allocate_ids(env.paths, 2, token=lambda: next(tokens))
    assert ids == ["p1-cccc", "p1-dddd"] and (env.paths.issued / "p1-cccc").is_file()


def test_bad_pass_or_tester_ids_are_refused(tmp_path: Path) -> None:
    for pass_id, tester in [("Bad", "p1"), ("pass-1", "p/1"), ("../x", "p1")]:
        with pytest.raises(SandboxError):
            candidates.Paths(tmp_path, tmp_path, pass_id, tester)


# AT-17: the image copies must equal the repository files -------------------------------------
def _sums(**over: str) -> bytes:
    import hashlib

    from scripts.qa.sandbox import QA_DIR

    lines = []
    for name in ("io.py", "submission.py"):
        digest = (
            over.get(name.split(".")[0]) or hashlib.sha256((QA_DIR / name).read_bytes()).hexdigest()
        )
        lines.append(f"{digest}  /opt/qa/{name}")
    return "\n".join(lines).encode()


def test_matching_module_copies_pass() -> None:
    check_module_copies(_sums())


@pytest.mark.parametrize("which", ["io", "submission"])
def test_a_differing_copy_of_either_module_refuses_the_pass(which: str) -> None:
    with pytest.raises(SandboxError, match="differs"):
        check_module_copies(_sums(**{which: "0" * 64}))


def test_a_missing_or_extra_line_refuses_the_pass() -> None:
    with pytest.raises(SandboxError):
        check_module_copies(_sums().splitlines()[0])
    with pytest.raises(SandboxError):
        check_module_copies(_sums() + b"\n" + b"a" * 64 + b"  /opt/qa/extra.py")
