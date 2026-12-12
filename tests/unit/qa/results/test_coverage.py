"""AT-23: the pass record's coverage section, from the saved assignments and the stored sheets."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest
from scripts.qa import findings, passes, results, session_record
from scripts.qa.textio import Refused
from tests.unit.qa.results._world import L1, L2, PAGE, PASS, World

NEEDLES = (b"qamark0042", b"tok-sheet-test")
DAY = datetime.date(2026, 12, 12)


@pytest.fixture()
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def publish(world: World, tmp_path: Path, *, legacy: bool = False) -> str:
    target = findings.publish(
        world.findings_root, PASS, NEEDLES, world.refusal, records_dir=tmp_path / "rec", today=DAY, docs=world.folder / "docs-snapshot",
        assignments=None if legacy else passes.read_assignments(world.folder),
        scope_of=lambda ident: session_record.stored_sheet_scope(
            world.folder, world.findings_root, ident
        ),
    )  # fmt: skip
    return target.read_text()


def section(text: str, label: str) -> dict[str, str]:
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"Coverage {label}"))
    rows = {}
    for ln in lines[start + 4 :]:
        if not ln.startswith("| "):
            break
        key, state = (c.strip() for c in ln.strip("|").split("|"))
        rows[key] = state
    return rows


def test_each_assigned_key_lists_its_effective_state_and_an_unnamed_check_is_not_run(
    world: World, tmp_path: Path
) -> None:
    sess = world.session(L1)
    bug, sheet = sess.ids[0], sess.ids[1]
    assert sess.publish(sess.bug(bug)).published == 1
    findings.write_triage(world.findings_root, PASS, bug, "v1")
    entries = {"LIB-01": "pass", "LIB-02": ("fail", bug), "LIB-04": "blocked"}
    assert sess.publish(sess.sheet(sheet, entries)).published == 1
    text = publish(world, tmp_path)
    rows = section(text, "LIB")
    every = {c: "not-run" for c in world.saved.testers[L1]["checks"]}  # type: ignore[union-attr]
    assert rows == {**every, "LIB-01": "pass", "LIB-02": "fail", "LIB-04": "blocked"}
    assert "Coverage LIB (l1-lib): 1 pass, 1 fail, 1 blocked, 7 not-run" in text


def test_two_sheets_for_one_key_give_the_worst_state() -> None:
    low = {"LIB-01": ("pass", ""), "LIB-02": ("blocked", "")}
    high = {"LIB-01": ("fail", "x"), "LIB-02": ("pass", "")}
    saved = {"t": {"group": "library", "checklist_group": "LIB", "checks": ["LIB-01", "LIB-02"]}}
    lines = results.coverage_lines(saved, {"t": [low, high]})
    assert "| LIB-01 | fail |" in lines and "| LIB-02 | blocked |" in lines


def test_a_planned_group_with_no_sheet_lists_every_assigned_key_as_not_run(
    world: World, tmp_path: Path
) -> None:
    text = publish(world, tmp_path)
    rows = section(text, "LIB")
    assert rows and set(rows.values()) == {"not-run"}
    assert set(section(text, "run")) == {PAGE}  # the doc-walk tester's one page


def test_a_stored_sheet_with_a_check_of_a_group_its_context_does_not_own_stops_publish(
    world: World, tmp_path: Path
) -> None:
    sess = world.session(L1)
    ident = sess.ids[0]
    assert sess.publish(sess.sheet(ident, {"LIB-01": "pass"})).published == 1
    stored = sess.folder / "results" / f"{ident}.results.toml"
    stored.write_text(stored.read_text().replace("LIB-01", "SCAN-01"))
    with pytest.raises(Refused, match="not assigned"):
        publish(world, tmp_path)
    assert not (tmp_path / "rec").exists()


def test_a_legacy_pass_without_assignments_keeps_its_previous_output(
    world: World, tmp_path: Path
) -> None:
    text = publish(world, tmp_path, legacy=True)
    assert "Coverage" not in text and text == "# QA-BETA pass pass-1\n\nFindings: 0\n\n"


def test_the_doc_walk_group_is_reported_by_its_pages(world: World, tmp_path: Path) -> None:
    sess = world.session(L2)
    assert sess.publish(sess.sheet(sess.ids[0], {PAGE: "pass"})).published == 1
    assert section(publish(world, tmp_path), "run") == {PAGE: "pass"}
