"""Witnesses that no CLI output carries today (plan 1.1a section 2, plan 1.1b section 3).

They run the real command and reach one level below its output: the engine's own route summary,
and a narrowed strict stream through the CLI's real sink and run folder.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from decoy.cli.io import is_run_id
from tests.e2e.run_boundary import _harness as h
from tests.e2e.run_boundary._project import PIPELINE, Shape

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the strict stages are POSIX only"),
    pytest.mark.usefixtures("force_absent_companion"),
]


def test_route_decline_shown_has_a_registered_decline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine's `route_summary` names a registered `route` code for the shuffle table, though
    the CLI result carries none (it drops per-table declines; SR-C1 shows them).

    The companion is absent here, as in every scenario, so the first decline may be the
    companion's absence: the witness is that a registered code exists, not which one."""
    from decoy_engine import reasons, route_summary
    from decoy_engine import run_pipeline as real

    seen: list[Any] = []

    def spy(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs)  # type: ignore[arg-type]
        seen.append(result)
        return result

    session = h.make_session(tmp_path, Shape(shuffle=True), monkeypatch)
    with mock.patch("decoy_engine.run_pipeline", spy):
        cap = session.invoke(["run", str(PIPELINE), "--json"])
    assert cap.exit_code == 0, cap.stdout[:300]
    declines = route_summary(seen[0].quality_metrics).declines
    assert [d.table for d in declines] == ["t1"]
    assert reasons.find("route", declines[0].code) is not None


# --- plan 1.1b, section 3: the narrowed stream gives the bytes of the full run ------------


def _narrow(monkeypatch: pytest.MonkeyPatch, rerun: frozenset[str], written: list[str]) -> None:
    """Drive the seam a resume will: the same call, `stream_tables` = the rerun set, the real sink
    and run folder, and the other tables named as written."""
    from decoy.cli.run import _execute

    real_refuse = _execute.refuse_missing_targets
    monkeypatch.setattr(_execute, "targeted_tables", lambda _config: rerun)
    monkeypatch.setattr(
        _execute,
        "refuse_missing_targets",
        lambda config, outputs, done=(): real_refuse(config, outputs, [*done, *written]),
    )


def _csv(root: Path, run_id: str, table: str) -> bytes:
    folder = root / "out" / PIPELINE.parent.name
    return (folder / run_id / f"{table}.csv").read_bytes()


def _run_ids(root: Path) -> list[str]:
    folder = root / "out" / PIPELINE.parent.name
    return sorted(p.name for p in folder.iterdir() if p.is_dir() and is_run_id(p.name))


def _narrowed_matches_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: Shape, rerun: str, others: list[str]
) -> None:
    session = h.make_session(tmp_path, shape, monkeypatch)
    full = session.invoke(["run", str(PIPELINE), "--chunked", "--json"])
    assert full.exit_code == 0, full.stdout[:400]
    (full_id,) = _run_ids(session.root)
    _narrow(monkeypatch, frozenset({rerun}), others)
    narrowed = session.invoke(["run", str(PIPELINE), "--chunked", "--json"])
    assert narrowed.exit_code == 0, narrowed.stdout[:600]
    second_id = next(i for i in _run_ids(session.root) if i != full_id)
    folder = session.root / "out" / PIPELINE.parent.name / second_id
    assert sorted(f.name for f in folder.glob("*.csv")) == [f"{rerun}.csv"], "not a narrowed run"
    assert _csv(session.root, second_id, rerun) == _csv(session.root, full_id, rerun)


def test_narrowed_stream_one_of_three(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _narrowed_matches_full(tmp_path, monkeypatch, Shape(tables=3), "t2", ["t1", "t3"])


def test_narrowed_stream_fk_child_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _narrowed_matches_full(tmp_path, monkeypatch, Shape(fk=True), "orders", ["customers"])
