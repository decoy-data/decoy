"""AT-10 (host candidate step) and AT-17 (module copies): real files, the real `findings.write`.

Every candidate goes through the one choke point with the token as an in-memory needle. A refused
one is an event and is kept node-local; it is never published.
"""

from __future__ import annotations

import datetime
import errno
import os
from pathlib import Path

import pytest
from scripts.qa import findings, io, sweep, textio
from scripts.qa.sandbox import SandboxError, candidates, check_module_copies
from scripts.qa.sandbox.session import Paths, Session, SessionConfig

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
    """One session of tester `p1`: the real session folder, session file and scan inputs."""

    def __init__(
        self, tmp: Path, *, persona: str = "P1", charter: str = "p1-solo-developer"
    ) -> None:
        run = tmp / "run"
        run.mkdir(mode=0o700)
        run.chmod(0o700)
        self.findings_root = tmp / "findings"
        self.paths = Paths(run, PASS, TESTER)
        self.paths.prepare()
        (self.paths.pass_dir / "needles.txt").write_text(f"{NEEDLE}\n")
        refusal = sweep.RefusalSet.build(["Zelda Quinn", datetime.date(2020, 1, 2)])
        (self.paths.pass_dir / "refusal.json").write_text(refusal.dumps())
        ctx = findings.HarnessContext(
            tester=TESTER, layer="L3", persona=persona, group="run", platform="linux-x86_64",
            cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab", corpus_item="single-csv-s",
        )  # fmt: skip
        self.session = Session.create(self.paths)
        self.ids = ["p1-aaaaaa", "p1-bbbbbb"]
        for i in self.ids:
            (self.paths.issued / i).write_text("")
        config = SessionConfig.for_launch(charter, self.findings_root, tuple(self.ids), ctx)
        io.publish_private_once(self.session.config, config.dumps())
        io.make_private_dir(self.session.inbox)
        self.pub = candidates.Publisher.load(self.session, TOKEN)

    def events(self) -> list[str]:
        folder = self.findings_root / PASS / "events"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def published(self) -> list[str]:
        folder = self.findings_root / PASS
        return (
            sorted(p.name for p in folder.iterdir() if p.name.endswith(".toml"))
            if folder.exists()
            else []
        )


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def kept_refused(env: Env) -> list[Path]:
    folder = env.session.refused
    return sorted(folder.iterdir()) if folder.exists() else []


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
    (kept,) = kept_refused(env)
    assert kept.stat().st_mode & 0o777 == 0o600 and planted.encode() in kept.read_bytes()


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
    assert (env.findings_root / PASS / "p1-aaaaaa.repro.sh").is_file()


@pytest.fixture()
def p3(tmp_path: Path) -> Env:
    (tmp_path / "p3").mkdir()
    return Env(tmp_path / "p3", persona="P3", charter="p3-ci-engineer")


WORKFLOW = {"p1-aaaaaa.workflow.yml": b"name: ci\non: push\n"}


def test_a_workflow_is_accepted_from_p3_and_refused_from_p1_with_the_same_bytes(
    env: Env, p3: Env
) -> None:
    got = candidates.publish(p3.pub, WORKFLOW)
    assert got == candidates.Counts(1, 0) and got.ids == ()  # a workflow names no finding
    assert candidates.publish(env.pub, WORKFLOW) == candidates.Counts(0, 1)
    assert (p3.paths.pass_dir / "workflows" / "p1-aaaaaa.workflow.yml").is_file()
    assert not (env.paths.pass_dir / "workflows").exists()


def test_a_workflow_only_candidate_is_stored_under_workflows_and_never_as_a_finding(
    p3: Env,
) -> None:
    env = p3
    files = {"p1-aaaaaa.workflow.yml": b"name: ci\non: push\n"}
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 0, ("p1-aaaaaa",))
    assert (env.paths.pass_dir / "workflows" / "p1-aaaaaa.workflow.yml").is_file()
    assert env.published() == [] and not (env.findings_root / PASS / "workflows").exists()


@pytest.mark.parametrize("planted", [NEEDLE, TOKEN])
def test_a_workflow_holding_a_needle_or_the_token_is_refused(p3: Env, planted: str) -> None:
    env = p3
    files = {"p1-aaaaaa.workflow.yml": f"run: echo {planted}\n".encode()}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    assert not (env.paths.pass_dir / "workflows").exists()


def test_a_workflow_id_that_also_carries_a_record_is_refused(p3: Env) -> None:
    env = p3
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


def test_an_id_that_already_exists_is_refused_even_with_the_same_record(env: Env) -> None:
    """No replay: the second publish of an id is a refusal, whoever sends it and whatever it holds."""
    files = {"p1-aaaaaa.toml": candidate_text().encode()}
    assert candidates.publish(env.pub, files).published == 1
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    changed = {"p1-aaaaaa.toml": candidate_text(actual="something else").encode()}
    assert candidates.publish(env.pub, changed) == candidates.Counts(0, 1)
    stored = findings.read_record((env.findings_root / PASS / "p1-aaaaaa.toml").read_text())
    assert stored["actual"] == "output differs"


def test_skipped_entries_each_make_one_refused_event(env: Env) -> None:
    assert candidates.publish(env.pub, {}, skipped=2) == candidates.Counts(0, 2)
    assert env.events() == ["p1-candidate-refused-1.toml", "p1-candidate-refused-2.toml"]


def _context_file(env: Env, tmp_path: Path, **over: str) -> Path:
    base = {
        "tester": TESTER, "layer": "L3", "persona": "P1", "group": "run",
        "platform": "linux-x86_64", "cli_version": "1.0.0", "engine_version": "1.0.0",
        "bundle_digest": "sha256:ab", "corpus_item": "single-csv-s",
    } | over  # fmt: skip
    path = tmp_path / "context.toml"
    path.write_bytes(findings._render(base))
    return path


def test_a_good_context_is_accepted(env: Env, tmp_path: Path) -> None:
    got = candidates.checked_context(env.paths, _context_file(env, tmp_path))
    assert got.platform == "linux-x86_64" and got.group == "run"


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"platform": "macos-arm64"}, "platform"),  # a supported target, but not the Linux one
        ({"platform": "linux-aarch64"}, "platform"),
        ({"group": "no-such-group"}, "group"),
        ({"layer": "L9"}, "layer"),
        ({"cli_version": "1.0"}, "cli_version"),
        ({"bundle_digest": "ab"}, "bundle_digest"),
        ({"corpus_item": "no-such-item"}, "corpus_item"),
        ({"tester": "p9"}, "another tester"),
    ],
)
def test_a_context_the_registry_refuses_stops_the_launch_before_the_tester(
    env: Env, tmp_path: Path, over: dict[str, str], match: str
) -> None:
    with pytest.raises(SandboxError, match=match):
        candidates.checked_context(env.paths, _context_file(env, tmp_path, **over))


def test_the_inbox_reader_skips_links_and_folders_and_keeps_regular_files(env: Env) -> None:
    inbox = env.session.inbox
    (inbox / "p1-aaaaaa.toml").write_text("ok")
    (inbox / "link.toml").symlink_to("/etc/hostname")
    (inbox / "sub").mkdir()
    files, skipped = candidates.read_inbox(inbox)
    assert files == {"p1-aaaaaa.toml": b"ok"} and skipped == 2


def test_an_inbox_listing_error_stops_the_step_and_keeps_the_inbox(env: Env) -> None:
    env.session.inbox.rmdir()
    with pytest.raises(SandboxError, match="listed"):
        candidates.read_inbox(env.session.inbox)


def test_a_read_fault_on_a_regular_file_stops_intake_and_is_not_a_refusal(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    (env.session.inbox / "p1-aaaaaa.toml").write_text("ok")

    def denied(path: Path) -> int:
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(io, "open_read_nofollow", denied)
    with pytest.raises(SandboxError, match="could not be read"):
        candidates.read_inbox(env.session.inbox)
    with pytest.raises(PermissionError):
        textio.read_inbox_file(env.session.inbox / "p1-aaaaaa.toml", 100)
    assert (env.session.inbox / "p1-aaaaaa.toml").exists()


def test_removing_the_inbox_removes_links_without_following_them(env: Env, tmp_path: Path) -> None:
    target = tmp_path / "keep.txt"
    target.write_text("keep")
    (env.session.inbox / "l").symlink_to(target)
    (env.session.inbox / "d").mkdir()
    (env.session.inbox / "d" / "f").write_text("x")
    candidates.remove_tree(env.session.inbox)
    assert not env.session.inbox.exists() and target.read_text() == "keep"


def test_ids_are_tester_scoped_opaque_unique_and_retried_on_collision(env: Env) -> None:
    tokens = iter(["cccc", "cccc", "dddd"])
    ids = candidates.allocate_ids(env.paths, 2, token=lambda: next(tokens))
    assert ids == ["p1-cccc", "p1-dddd"] and (env.paths.issued / "p1-cccc").is_file()


def test_bad_pass_or_tester_ids_are_refused(tmp_path: Path) -> None:
    for pass_id, tester in [("Bad", "p1"), ("pass-1", "p/1"), ("../x", "p1")]:
        with pytest.raises(SandboxError):
            Paths(tmp_path, pass_id, tester)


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


# B2 and B3: one candidate failing never stops the intake -------------------------------------
def test_a_record_that_names_another_id_is_refused_and_not_published_under_it(env: Env) -> None:
    """B3: the file name is the issued id; the record may not publish under any other id."""
    files = {"p1-aaaaaa.toml": candidate_text(id="p1-made-up-id").encode()}
    assert candidates.publish(env.pub, files) == candidates.Counts(0, 1)
    assert env.published() == [] and len(env.events()) == 1


def test_two_files_that_claim_one_record_id_publish_only_the_one_that_owns_it(env: Env) -> None:
    files = {
        "p1-aaaaaa.toml": candidate_text(id="p1-aaaaaa").encode(),
        "p1-bbbbbb.toml": candidate_text(id="p1-aaaaaa", actual="second").encode(),
    }
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 1)
    assert env.published() == ["p1-aaaaaa.toml"]
    stored = findings.read_record((env.findings_root / PASS / "p1-aaaaaa.toml").read_text())
    assert stored["actual"] == "output differs"


def test_findings_write_refuses_a_record_id_that_is_not_the_expected_one(env: Env) -> None:
    kwargs = dict(context=env.pub.config.context)
    candidate = findings.read_candidate(candidate_text())
    root = env.findings_root
    with pytest.raises(findings.Refused):
        findings.write(root, PASS, candidate, env.pub.scan.needles, env.pub.scan.refusal,
                       expected_id="p1-bbbbbb", **kwargs)  # fmt: skip
    assert not (root / PASS / "p1-aaaaaa.toml").exists()
    findings.write(root, PASS, candidate, env.pub.scan.needles, env.pub.scan.refusal,
                   expected_id="p1-aaaaaa", **kwargs)  # fmt: skip
    assert (root / PASS / "p1-aaaaaa.toml").is_file()


def test_a_stray_file_sent_again_with_new_content_is_refused_twice_and_the_node_goes_on(
    env: Env,
) -> None:
    """B2: the second `notes.md` once raised from the keep step and locked every later launch."""
    assert candidates.publish(env.pub, {"notes.md": b"attempt one"}) == candidates.Counts(0, 1)
    assert candidates.publish(env.pub, {"notes.md": b"attempt two"}) == candidates.Counts(0, 1)
    assert sorted(p.read_bytes() for p in kept_refused(env)) == [b"attempt one", b"attempt two"]
    assert not [p for p in kept_refused(env) if "notes" in p.name], "no name the tester chose"


def test_a_refused_id_reissued_with_new_content_is_refused_again_without_an_error(env: Env) -> None:
    first = {"p1-aaaaaa.toml": candidate_text(actual="qamark0042").encode()}
    second = {"p1-aaaaaa.toml": candidate_text(actual="qamark0042 again").encode()}
    assert candidates.publish(env.pub, first) == candidates.Counts(0, 1)
    assert candidates.publish(env.pub, second) == candidates.Counts(0, 1)
    assert len(kept_refused(env)) == 2 and len(env.events()) == 2


def test_the_same_refused_bytes_again_are_kept_once(env: Env) -> None:
    files = {"notes.md": b"same"}
    candidates.publish(env.pub, files)
    candidates.publish(env.pub, files)
    assert len(kept_refused(env)) == 1


def test_an_id_published_with_other_content_does_not_stop_the_next_candidate(env: Env) -> None:
    assert candidates.publish(env.pub, {"p1-aaaaaa.toml": candidate_text().encode()}).published == 1
    files = {
        "p1-aaaaaa.toml": candidate_text(actual="changed").encode(),
        "p1-bbbbbb.toml": candidate_text(id="p1-bbbbbb").encode(),
    }
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 1)
    assert env.published() == ["p1-aaaaaa.toml", "p1-bbbbbb.toml"]


def test_a_workflow_id_taken_with_other_bytes_is_refused_without_an_error(p3: Env) -> None:
    env = p3
    assert candidates.publish(env.pub, {"p1-aaaaaa.workflow.yml": b"name: a\n"}).published == 1
    got = candidates.publish(env.pub, {"p1-aaaaaa.workflow.yml": b"name: b\n"})
    assert got == candidates.Counts(0, 1)


# M3: the inbox is read through one descriptor ---------------------------------------------------
@pytest.fixture()
def alarm():
    """A hang would stall the whole run, so a blocked open fails the test after 10 seconds."""
    import signal

    def boom(*_: object) -> None:
        raise AssertionError("the open of an inbox entry blocked")

    old = signal.signal(signal.SIGALRM, boom)
    signal.alarm(10)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, old)


def test_a_fifo_in_the_inbox_is_skipped_and_never_blocks_the_reader(env: Env, alarm) -> None:
    os.mkfifo(env.session.inbox / "p1-aaaaaa.toml")
    (env.session.inbox / "p1-bbbbbb.toml").write_text("ok")
    files, skipped = candidates.read_inbox(env.session.inbox)
    assert files == {"p1-bbbbbb.toml": b"ok"} and skipped == 1


def test_a_link_and_an_oversize_file_are_refused_through_the_descriptor(env: Env) -> None:
    target = env.session.inbox.parent / "outside.txt"
    target.write_text("secret")
    link = env.session.inbox / "l"
    link.symlink_to(target)
    big = env.session.inbox / "big"
    big.write_bytes(b"x" * 11)
    with pytest.raises(textio.Refused):
        textio.read_inbox_file(link, 100)
    with pytest.raises(textio.Refused, match="size"):
        textio.read_inbox_file(big, 10)
    assert textio.read_inbox_file(big, 11) == b"x" * 11


def test_a_store_error_on_one_id_is_a_refusal_and_the_intake_goes_on(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An id that raises `AlreadyPublished` with no record behind it (a clash on an artifact name)
    once escaped `_same_record` as a `FileNotFoundError` and aborted the whole step."""
    from scripts.qa import io

    real = findings.write

    def write(root, pass_id, candidate, *args, **kwargs):
        if candidate["id"] == "p1-aaaaaa":
            raise io.AlreadyPublished("clash")
        return real(root, pass_id, candidate, *args, **kwargs)

    monkeypatch.setattr(findings, "write", write)
    files = {
        "p1-aaaaaa.toml": candidate_text().encode(),
        "p1-bbbbbb.toml": candidate_text(id="p1-bbbbbb").encode(),
    }
    assert candidates.publish(env.pub, files) == candidates.Counts(1, 1)
    assert env.published() == ["p1-bbbbbb.toml"] and len(kept_refused(env)) == 1
