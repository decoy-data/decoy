"""AT-22: the host candidate step takes a results sheet to `results.write` and nowhere else."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.qa import derived_ids, findings, results
from scripts.qa.sandbox import candidates
from scripts.qa.sandbox.result import SessionResult
from tests.unit.qa.results._world import L1, PASS, World, bug_candidate


@pytest.fixture()
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def stored_sheets(world: World) -> list[str]:
    folder = world.findings_root / PASS / "results"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def events(world: World) -> list[str]:
    folder = world.findings_root / PASS / "events"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def line(sess, counts: candidates.Counts) -> str:
    done = SessionResult("ok", counts.published, counts.refused, counts.ids)
    return candidates.handback(sess.tester, "s1", len(sess.ids), done)


def test_a_sheet_goes_to_results_write_and_nowhere_else(world: World) -> None:
    sess = world.session(L1)
    ident = sess.ids[0]
    counts = sess.publish(sess.sheet(ident, {"LIB-01": "pass", "LIB-04": "blocked"}))
    assert counts == candidates.Counts(1, 0)
    assert stored_sheets(world) == [f"{ident}.results.toml"]
    assert not list(sess.folder.glob("*.toml"))  # no finding record, no verdict
    assert results.read_stored(
        (sess.folder / "results" / f"{ident}.results.toml").read_bytes(),
        world.scope_of(ident), sess.pub.scan.needles,
    )  # fmt: skip


def test_a_sheet_only_hand_back_has_no_findings_and_no_ids(world: World) -> None:
    sess = world.session(L1)
    counts = sess.publish(sess.sheet(sess.ids[0], {"LIB-01": "pass"}))
    assert counts.published == 1 and counts.ids == ()
    text = line(sess, counts)
    assert "findings=0" in text and text.endswith("ids=")


def test_a_persona_context_refuses_a_sheet_that_a_checklist_context_accepts(
    world: World, tmp_path: Path
) -> None:
    sheet_for = lambda sess: sess.sheet(sess.ids[0], {"LIB-01": "pass"})  # noqa: E731
    ok = world.session(L1)
    assert ok.publish(sheet_for(ok)).published == 1
    from tests.unit.qa.test_candidates import Env

    (tmp_path / "p1env").mkdir()
    persona = Env(tmp_path / "p1env")  # persona P1, charter p1-solo-developer
    files = {"p1-aaaaaa.results.toml": sheet_for(ok)[f"{ok.ids[0]}.results.toml"]}
    assert candidates.publish(persona.pub, files) == candidates.Counts(0, 1)
    assert persona.events() == ["p1-candidate-refused-1.toml"]


def test_an_id_that_carries_both_a_record_and_a_sheet_is_refused(world: World) -> None:
    sess = world.session(L1)
    ident = sess.ids[0]
    files = {**sess.sheet(ident, {"LIB-01": "pass"}), **sess.bug(ident)}
    assert sess.publish(files) == candidates.Counts(0, 1)
    assert stored_sheets(world) == [] and not list(sess.folder.glob("*.toml"))


def test_a_refused_sheet_makes_a_candidate_refused_event(world: World) -> None:
    sess = world.session(L1)
    counts = sess.publish(sess.sheet(sess.ids[0], {"SCAN-01": "pass"}))
    assert counts == candidates.Counts(0, 1)
    assert events(world) == [f"{L1}-candidate-refused-1.toml"] and stored_sheets(world) == []
    assert len(list(sess.session.refused.iterdir())) == 1  # the bytes stay node-local


@pytest.mark.parametrize("sheet_first", [True, False])
def test_a_sheet_resolves_its_link_whatever_the_order_of_the_ids(
    world: World, sheet_first: bool
) -> None:
    sess = world.session(L1, n=3)
    low, mid, high = sorted(sess.ids)
    sheet_id, bug_id, bad_id = (low, high, mid) if sheet_first else (high, low, mid)
    files = {
        **sess.sheet(sheet_id, {"LIB-01": ("fail", bug_id), "LIB-02": "pass"}),
        **sess.bug(bug_id),
        f"{bad_id}.toml": bug_candidate(bad_id, actual="row for Zelda Quinn"),
        f"{bad_id}.repro.sh": b"decoy run shop\n",
    }
    counts = sess.publish(files)
    assert counts == candidates.Counts(2, 1) and counts.ids == (bug_id,)
    assert stored_sheets(world) == [f"{sheet_id}.results.toml"]
    text = line(sess, counts)
    assert "findings=1" in text and f"ids={bug_id}" in text and bad_id not in text


def test_a_sheet_that_links_a_refused_finding_is_refused(world: World) -> None:
    sess = world.session(L1)
    sheet_id, bad_id = sess.ids[:2]
    files = {
        **sess.sheet(sheet_id, {"LIB-01": ("fail", bad_id)}),
        f"{bad_id}.toml": bug_candidate(bad_id, actual="row for Zelda Quinn"),
        f"{bad_id}.repro.sh": b"x\n",
    }
    assert sess.publish(files) == candidates.Counts(0, 2)
    assert stored_sheets(world) == []


def test_a_bug_without_its_repro_is_not_a_link_target(world: World) -> None:
    sess = world.session(L1)
    sheet_id, bug_id = sess.ids[:2]
    files = {
        **sess.sheet(sheet_id, {"LIB-01": ("fail", bug_id)}),
        f"{bug_id}.toml": bug_candidate(bug_id),
    }
    assert sess.publish(files).published == 0  # the bug is refused for its missing repro


def test_a_usability_finding_is_not_a_link_target(world: World) -> None:
    sess = world.session(L1)
    sheet_id, other = sess.ids[:2]
    usable = findings._render(
        {"id": other, "kind": "usability", "command": "decoy run shop", "config": "values removed",
         "expected": "docs/cli-reference.md:1", "actual": "the output was unclear"}
    )  # fmt: skip
    files = {**sess.sheet(sheet_id, {"LIB-01": ("fail", other)}), f"{other}.toml": usable}
    counts = sess.publish(files)
    assert counts == candidates.Counts(1, 1) and counts.ids == (other,)  # only the finding landed
    assert stored_sheets(world) == []


def test_the_sheet_is_owned_by_the_session_that_was_issued_the_id(world: World) -> None:
    first = world.session(L1)
    second = world.session(L1)
    assert set(first.ids).isdisjoint(second.ids)
    foreign = first.ids[0]
    counts = second.publish({f"{foreign}.results.toml": b""})
    assert counts == candidates.Counts(0, 1)  # not an id this session was issued
    assert derived_ids.owns(foreign, L1)
