"""The saved session record (`scripts/qa/session_record.py`): the permission policy, the owner of a
stored file and the binding of a findings folder to its run folder."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from scripts.qa import findings, session_record, submission
from scripts.qa.sandbox import SandboxError, session
from scripts.qa.session_record import SessionConfig, SessionRecordError, allowed_types
from tests.unit.qa._paths import QA_SCRIPTS
from tests.unit.qa.results._world import L1, PASS, World

CTX = findings.HarnessContext(
    tester="t1", layer="L1", persona="", group="library", platform="linux-x86_64",
    cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab", checklist_group="LIB",
)  # fmt: skip
ROOT = Path("/findings")


def test_the_checked_in_charters_get_the_policy_the_plan_names() -> None:
    assert allowed_types("checklist-pass", "") == ("finding", "check-results")
    assert allowed_types("doc-walk", "") == ("finding", "check-results")
    assert allowed_types("p1-solo-developer", "P1") == ("finding",)
    assert allowed_types("p3-ci-engineer", "P3") == ("finding", "workflow-candidate")
    assert allowed_types("triager", "") == ("finding",)  # an empty persona alone grants nothing


def test_a_launch_saves_the_whole_policy_and_it_reloads_as_written() -> None:
    config = SessionConfig.for_launch("checklist-pass", ROOT, ("t1-aaaaaa",), CTX)
    assert config.allowed == ("finding", "check-results")
    assert SessionConfig.loads(config.dumps().decode()) == config


def test_an_envelope_saved_by_the_older_launcher_loads_and_stays_the_authority() -> None:
    old = SessionConfig("checklist-pass", ROOT, (), ("finding",), CTX)
    again = SessionConfig.loads(old.dumps().decode())
    assert again.allowed == ("finding",) and submission.CHECK_RESULTS not in again.allowed


@pytest.mark.parametrize(
    "allowed",
    [
        ("finding", "workflow-candidate"),  # outside the policy of an L1 checklist charter
        ("finding", "mystery"),
        ("finding", "finding"),  # twice
        ("check-results",),  # no finding permission
        (),
    ],
)
def test_a_saved_permission_outside_the_current_policy_is_refused(allowed: tuple[str, ...]) -> None:
    with pytest.raises(SandboxError):
        SessionConfig("checklist-pass", ROOT, (), allowed, CTX)
    with pytest.raises(SessionRecordError):
        SessionConfig.loads(
            SessionConfig("checklist-pass", ROOT, (), ("finding",), CTX)
            .dumps()
            .decode()
            .replace('allowed = "finding"', f'allowed = "{",".join(allowed)}"')
        )


def test_the_sandbox_keeps_the_names_and_the_error_class_callers_already_use() -> None:
    assert session.SessionConfig is SessionConfig and session.allowed_types is allowed_types
    assert session.persona_of("p3-ci-engineer") == "P3" and SandboxError is SessionRecordError


def test_session_record_never_imports_the_sandbox_package() -> None:
    tree = ast.parse((QA_SCRIPTS / "session_record.py").read_text())
    names = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + [
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    ]
    assert not any("sandbox" in name for name in names)


def test_the_owner_of_an_id_is_its_one_saved_session(tmp_path: Path) -> None:
    world = World(tmp_path)
    first, second = world.session(L1), world.session(L1)
    config, name = session_record.owner_of(world.folder, second.ids[0])
    assert name == second.session.name and config.ids == tuple(second.ids)
    assert first.session.name != name
    with pytest.raises(SessionRecordError, match="unique saved owner"):
        session_record.owner_of(world.folder, "l1-lib-0000000000ff")


def test_two_sessions_that_claim_one_id_are_ambiguous(tmp_path: Path) -> None:
    world = World(tmp_path)
    first, second = world.session(L1), world.session(L1)
    second.session.config.write_bytes(
        SessionConfig.for_launch(
            first.config.charter, world.findings_root, (first.ids[0],), first.config.context
        ).dumps()
    )
    with pytest.raises(SessionRecordError, match="unique saved owner"):
        session_record.owner_of(world.folder, first.ids[0])


def test_the_binding_is_made_once_and_a_second_run_folder_is_refused(tmp_path: Path) -> None:
    findings_root = tmp_path / "findings"
    one, two = tmp_path / "run1" / PASS, tmp_path / "run2" / PASS
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    session_record.bind(findings_root, one)
    session_record.bind(findings_root, one)  # the same pairing again is fine
    session_record.require_binding(findings_root, one)
    with pytest.raises(SessionRecordError, match="bound to another"):
        session_record.bind(findings_root, two)
    with pytest.raises(SessionRecordError, match="bound to another"):
        session_record.require_binding(findings_root, two)


def test_a_read_never_creates_a_binding_and_a_missing_store_is_refused(tmp_path: Path) -> None:
    run = tmp_path / "run" / PASS
    run.mkdir(parents=True)
    with pytest.raises(SessionRecordError, match="no findings store"):
        session_record.require_binding(tmp_path / "findings", run)
    assert not (tmp_path / "findings").exists()
    (tmp_path / "findings" / PASS).mkdir(parents=True)  # a folder with no marker and no record
    with pytest.raises(SessionRecordError, match="no findings store"):
        session_record.require_binding(tmp_path / "findings", run)
    assert not (tmp_path / "findings" / PASS / session_record.BINDING).exists()


def test_a_standalone_store_and_a_run_store_are_different_kinds_of_pairing(tmp_path: Path) -> None:
    run = tmp_path / "run" / PASS
    run.mkdir(parents=True)
    store = tmp_path / "findings"
    session_record.bind(store, run, standalone=True)
    session_record.bind(store, run, standalone=True)
    session_record.require_binding(store, run)
    with pytest.raises(SessionRecordError, match="another run folder or kind"):
        session_record.bind(store, run)  # a launcher may not take over a standalone store


def test_a_populated_store_with_no_marker_never_starts_standalone_and_a_fresh_run_has_no_owner(
    tmp_path: Path,
) -> None:
    world = World(tmp_path / "a")
    sess = world.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    (sess.folder / session_record.BINDING).unlink()
    with pytest.raises(SessionRecordError, match="cannot start standalone"):
        session_record.bind(world.findings_root, world.folder, standalone=True)
    fresh = tmp_path / "b" / "runs" / PASS  # a run folder that has no `testers/` at all
    fresh.mkdir(parents=True)
    with pytest.raises(SessionRecordError, match="unique saved owner"):
        session_record.require_binding(world.findings_root, fresh)


def test_a_populated_legacy_folder_is_adopted_only_when_every_file_has_its_saved_owner(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    sess = world.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    (sess.folder / session_record.BINDING).unlink()  # a folder from before the binding
    session_record.require_binding(world.findings_root, world.folder)  # verified, not created
    assert not (sess.folder / session_record.BINDING).exists()
    stray = sess.folder / "l1-lib-0000000000ff.toml"
    stray.write_bytes((sess.folder / f"{sess.ids[0]}.toml").read_bytes())
    with pytest.raises(SessionRecordError, match="unique saved owner"):
        session_record.bind(world.findings_root, world.folder)
    assert not (sess.folder / session_record.BINDING).exists()
