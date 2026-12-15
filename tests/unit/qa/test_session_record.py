"""The saved session record (`scripts/qa/session_record.py`): the permission policy, the owner of a
stored file and the binding of a findings folder to its run folder."""

from __future__ import annotations

import ast
import errno
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from scripts.qa import findings, io, session_record, submission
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


def _runs(tmp_path: Path) -> tuple[Path, Path, Path]:
    one, two = tmp_path / "run1" / PASS, tmp_path / "run2" / PASS
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    return tmp_path / "findings", one, two


def test_a_pairing_is_made_once_on_both_sides_and_the_same_pairing_again_is_fine(
    tmp_path: Path,
) -> None:
    root, one, two = _runs(tmp_path)
    store = session_record.open_store(root, one, create=session_record.RUN)
    assert store.kind == "run" and store.folder == root / PASS and store.pass_dir == one.resolve()
    again = session_record.open_store(root, one, create=session_record.RUN)
    assert again == store and session_record.open_store(root, one) == store
    mine, theirs = root / PASS / session_record.BINDING, one / session_record.PAIRED
    assert mine.read_bytes() == theirs.read_bytes()
    assert mine.read_text().startswith("qa-pairing 1\nrun\n")  # versioned
    with pytest.raises(SessionRecordError, match="another run folder or kind"):
        session_record.open_store(root, two, create=session_record.RUN)
    with pytest.raises(SessionRecordError, match="not paired"):
        session_record.open_store(root, two)


def test_a_read_creates_nothing_and_a_missing_or_unpaired_folder_is_refused(tmp_path: Path) -> None:
    root, one, _ = _runs(tmp_path)
    with pytest.raises(SessionRecordError, match="no findings store"):
        session_record.open_store(root, one)
    assert not root.exists() and not (one / session_record.PAIRED).exists()
    (root / PASS).mkdir(parents=True)  # a folder, but no marker on either side
    with pytest.raises(SessionRecordError, match="not paired"):
        session_record.open_store(root, one)
    assert not (root / PASS / session_record.BINDING).exists()
    with pytest.raises(SessionRecordError, match="no run folder"):
        session_record.open_store(root, tmp_path / "missing" / PASS)


def test_run_and_standalone_pairings_do_not_mix(tmp_path: Path) -> None:
    root, one, _ = _runs(tmp_path)
    session_record.open_store(root, one, create=session_record.STANDALONE)
    assert session_record.open_store(root, one).kind == "standalone"
    with pytest.raises(SessionRecordError, match="another run folder or kind"):
        session_record.open_store(root, one, create=session_record.RUN)


@pytest.mark.parametrize("kind", ["run", "standalone"])
def test_a_folder_that_holds_any_file_and_no_marker_is_never_paired(
    tmp_path: Path, kind: str
) -> None:
    root, one, _ = _runs(tmp_path)
    (root / PASS).mkdir(parents=True)
    (root / PASS / "stray.txt").write_text("x")
    with pytest.raises(SessionRecordError, match="holds files"):
        session_record.open_store(root, one, create=kind)
    assert not (one / session_record.PAIRED).exists()  # nothing was written, either side


def test_a_run_pairs_with_one_findings_root(tmp_path: Path) -> None:
    """R2-3: a second `--findings-root` for the same run is refused, and nothing is created."""
    world = World(tmp_path)
    sess = world.session(L1)
    assert sess.publish(sess.bug(sess.ids[0])).published == 1
    other = tmp_path / "typo"
    with pytest.raises(SessionRecordError, match="paired with another findings folder"):
        session_record.open_store(other, world.folder, create=session_record.RUN)
    assert not other.exists()
    (world.folder / session_record.PAIRED).unlink()  # the store marker alone is not a pairing
    with pytest.raises(SessionRecordError, match="not paired"):
        session_record.open_store(world.findings_root, world.folder)


@pytest.mark.parametrize("marker_kept", [True, False])
def test_a_folder_that_holds_only_events_is_never_paired(tmp_path: Path, marker_kept: bool) -> None:
    """R2-4: run A leaves an event and no finding; run B with the same pass name cannot take it."""
    a, b = World(tmp_path / "a"), World(tmp_path / "b")
    sess = a.session(L1)
    findings.write_event(a.findings_root, PASS, f"{L1}-stall-1", "stall", L1, "agent", 1)
    marker = sess.folder / session_record.BINDING
    if not marker_kept:
        marker.unlink()
    event = sess.folder / "events" / f"{L1}-stall-1.toml"
    before = event.read_bytes()
    with pytest.raises(SessionRecordError):
        session_record.open_store(a.findings_root, b.folder, create=session_record.RUN)
    assert not (b.folder / session_record.PAIRED).exists() and event.read_bytes() == before


def _fail_write_step(monkeypatch: pytest.MonkeyPatch, step: str, run: Path, folder: Path) -> None:
    """Make one write step of the pairing fail: a temp file, a link or a directory sync."""
    real_mkstemp, real_link, real_sync = tempfile.mkstemp, os.link, io._fsync_dir
    full = OSError(errno.ENOSPC, "no space left on device")

    def mkstemp(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        where = {"store-temp": folder, "run-temp": run}.get(step)
        if where is not None and Path(str(kwargs["dir"])) == where:
            raise full
        return real_mkstemp(*args, **kwargs)  # type: ignore[arg-type]

    def link(src: object, dst: object, *args: object, **kwargs: object) -> None:
        name = {"store-link": session_record.BINDING, "run-link": session_record.PAIRED}.get(step)
        if name is not None and Path(str(dst)).name == name:
            raise full
        real_link(src, dst, *args, **kwargs)  # type: ignore[arg-type]

    def sync(directory: Path) -> None:
        if step == "run-sync" and Path(directory) == run:
            raise OSError(errno.EIO, "input/output error")  # after the link: the marker exists
        real_sync(directory)

    monkeypatch.setattr(tempfile, "mkstemp", mkstemp)
    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(io, "_fsync_dir", sync)


@pytest.mark.parametrize("retry_root", ["same", "other"])
@pytest.mark.parametrize("step", ["store-temp", "store-link", "run-temp", "run-link", "run-sync"])
def test_a_failed_write_step_never_blocks_a_good_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, retry_root: str
) -> None:
    """Create only adds markers, so a failure at any write step leaves a state a retry can use."""
    root, run, _ = _runs(tmp_path)
    folder = (root / PASS).resolve()
    with monkeypatch.context() as m:
        _fail_write_step(m, step, run.resolve(), folder)
        with pytest.raises(SessionRecordError, match="cannot be made"):
            session_record.open_store(root, run, create=session_record.RUN)
    if step == "run-sync":  # the link had happened: both markers exist and the pairing is whole
        assert (run / session_record.PAIRED).exists() and (folder / session_record.BINDING).exists()
        store = session_record.open_store(root, run)
        assert session_record.open_store(root, run, create=session_record.RUN) == store
        return
    assert not (run / session_record.PAIRED).exists()
    good = root if retry_root == "same" else tmp_path / "other"
    store = session_record.open_store(good, run, create=session_record.RUN)
    assert session_record.open_store(good, run) == store


def _staging_name() -> str:
    """The temporary name `staged_private` really gives the store marker."""
    with io.staged_private(Path(tempfile.mkdtemp()) / session_record.BINDING) as staged:
        return staged.path.name


@pytest.mark.parametrize("beside_marker", [False, True])
def test_a_leftover_staging_name_of_our_marker_does_not_block_the_pairing(
    tmp_path: Path, beside_marker: bool
) -> None:
    """R6-1: a killed writer leaves a staging file of the marker; it is not a file of a record."""
    for name in ("findings", "other"):
        root, run = tmp_path / name, tmp_path / f"run-{name}" / PASS
        run.mkdir(parents=True)
        folder = (root / PASS).resolve()
        folder.mkdir(parents=True)
        (folder / _staging_name()).write_bytes(b"")
        if beside_marker:
            text = session_record._pairing(session_record.RUN, run.resolve(), folder)
            io.publish_private_once(folder / session_record.BINDING, text)
        store = session_record.open_store(root, run, create=session_record.RUN)
        assert session_record.open_store(root, run) == store


def test_a_run_whose_first_attempt_left_staging_and_a_marker_pairs_at_a_fresh_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, run, _ = _runs(tmp_path)
    folder = (root / PASS).resolve()
    folder.mkdir(parents=True)
    (folder / _staging_name()).write_bytes(b"")
    with monkeypatch.context() as m:
        _fail_write_step(m, "run-link", run.resolve(), folder)
        with pytest.raises(SessionRecordError, match="cannot be made"):
            session_record.open_store(root, run, create=session_record.RUN)
    assert not (run / session_record.PAIRED).exists()
    fresh = tmp_path / "fresh"
    assert session_record.open_store(fresh, run, create=session_record.RUN).folder.is_dir()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
@pytest.mark.parametrize("side", ["store", "run"])
def test_a_fifo_at_a_marker_path_is_refused_and_never_read(tmp_path: Path, side: str) -> None:
    """R7: a FIFO with no writer would hang a plain read; it is refused at once."""
    root, run, _ = _runs(tmp_path)
    folder = root / PASS
    folder.mkdir(parents=True)
    os.mkfifo(folder / session_record.BINDING if side == "store" else run / session_record.PAIRED)
    for create in (None, session_record.RUN):
        with pytest.raises(SessionRecordError, match="could not be read"):
            session_record.open_store(root, run, create=create)


@pytest.mark.parametrize("name", ["stray.txt", ".t1-001.toml.abcd1234.part"])
def test_any_other_file_in_the_findings_folder_still_blocks_the_pairing(
    tmp_path: Path, name: str
) -> None:
    root, run, _ = _runs(tmp_path)
    (root / PASS).mkdir(parents=True)
    (root / PASS / name).write_bytes(b"")
    with pytest.raises(SessionRecordError, match="holds files"):
        session_record.open_store(root, run, create=session_record.RUN)
    assert not (run / session_record.PAIRED).exists()


def test_a_copied_run_is_refused_even_when_the_original_store_is_moved_away(
    tmp_path: Path,
) -> None:
    """R6-2: no marker is replaced, so a copy cannot pair with a fresh root."""
    root, run, _ = _runs(tmp_path)
    session_record.open_store(root, run, create=session_record.RUN)
    copy = tmp_path / "copy" / PASS
    shutil.copytree(run, copy)
    shutil.move(str(root / PASS), str(tmp_path / "aside"))
    before = (copy / session_record.PAIRED).read_bytes()
    fresh = tmp_path / "fresh"
    with pytest.raises(SessionRecordError, match="another findings folder"):
        session_record.open_store(fresh, copy, create=session_record.RUN)
    assert (copy / session_record.PAIRED).read_bytes() == before and not fresh.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a folder with mode 000")
def test_an_unreadable_store_folder_is_refused_not_taken_for_missing(tmp_path: Path) -> None:
    """R6-3: a read error other than not-found never counts as no marker."""
    root, run, _ = _runs(tmp_path)
    session_record.open_store(root, run, create=session_record.RUN)
    before = (run / session_record.PAIRED).read_bytes()
    folder, fresh = root / PASS, tmp_path / "fresh"
    folder.chmod(0o000)
    try:
        with pytest.raises(SessionRecordError, match="could not be read"):
            session_record.open_store(root, run)
        with pytest.raises(SessionRecordError):
            session_record.open_store(fresh, run, create=session_record.RUN)
        assert (run / session_record.PAIRED).read_bytes() == before and not fresh.exists()
    finally:
        folder.chmod(0o700)
    assert session_record.open_store(root, run).kind == "run"


def test_a_run_marker_naming_a_folder_that_does_not_exist_is_refused_and_kept(
    tmp_path: Path,
) -> None:
    root, run, _ = _runs(tmp_path)
    lost = (tmp_path / "lost" / PASS).resolve()
    text = session_record._pairing(session_record.RUN, run.resolve(), lost)
    io.publish_private_once(run / session_record.PAIRED, text)
    with pytest.raises(SessionRecordError, match="another findings folder"):
        session_record.open_store(root, run, create=session_record.RUN)
    assert (run / session_record.PAIRED).read_bytes() == text and not root.exists()


def test_the_pairing_code_never_removes_or_replaces_a_marker() -> None:
    source = (QA_SCRIPTS / "session_record.py").read_text()
    for word in ("unlink", "os.replace", "os.remove", "rmtree"):
        assert word not in source, word


def test_a_store_marker_left_by_a_killed_attempt_is_finished_by_the_same_attempt(
    tmp_path: Path,
) -> None:
    root, run, _ = _runs(tmp_path)
    folder = (root / PASS).resolve()
    text = session_record._pairing(session_record.RUN, run.resolve(), folder)
    io.publish_private_once(folder / session_record.BINDING, text)
    with pytest.raises(SessionRecordError, match="not paired"):
        session_record.open_store(root, run)
    session_record.open_store(root, run, create=session_record.RUN)
    assert (run / session_record.PAIRED).read_bytes() == text
