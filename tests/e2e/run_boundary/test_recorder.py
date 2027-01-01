"""The recorder itself: it is deterministic, it ignores versions, and it checks the manifest hash.

P0-4 (two recordings in two scratch folders are the same files, tree included), P0-6 (a record
does not move with the engine version or the registry version), P0-7 (a manifest whose own
`manifest_hash` does not verify fails the recorder).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.e2e.run_boundary import _harness as h
from tests.e2e.run_boundary import _scenarios as sc
from tests.e2e.run_boundary._project import PIPELINE, Shape

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the strict stages are POSIX only"),
    pytest.mark.usefixtures("force_absent_companion"),
]
BY_NAME = {s.name: s for s in sc.SCENARIOS}
FIXED = (
    "plain_three_tables",
    "chunked_one_table_fails",
    "chunked_progress_events",
    "evidence_yaml",
    "evidence_decoy",
    "fixed_out_dir",
    "route_decline_shown",
)


@pytest.mark.parametrize("name", FIXED)
def test_two_recordings_are_the_same(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-4."""
    first = sc.record_scenario(BY_NAME[name], tmp_path / "one", monkeypatch)
    second = sc.record_scenario(BY_NAME[name], tmp_path / "two", monkeypatch)
    assert sc.dump(first) == sc.dump(second)
    assert first["tree"], "a record with an empty tree proves nothing about the tree"


def test_a_record_ignores_the_engine_and_cli_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-6."""
    import decoy_engine

    import decoy

    scenario = BY_NAME["evidence_yaml"]
    before = sc.record_scenario(scenario, tmp_path / "one", monkeypatch)
    monkeypatch.setattr(decoy_engine, "__version__", "99.0.0")
    monkeypatch.setattr(decoy, "__version__", "98.0.0")
    after = sc.record_scenario(scenario, tmp_path / "two", monkeypatch)
    assert sc.dump(before) == sc.dump(after)
    assert "99.0.0" not in sc.dump(after)


@pytest.mark.parametrize("holder", ("computer has", "container allows"))
def test_the_machines_memory_is_a_token_and_the_jobs_need_is_kept(
    holder: str, tmp_path: Path
) -> None:
    line = f"Memory: this job may need about 0.2 GB and this {holder} 43.1 GB."
    assert h.human_text(line, tmp_path) == [
        f"Memory: this job may need about 0.2 GB and this {holder} <ram> GB."
    ]


@pytest.mark.parametrize(
    "line",
    (
        "Memory: this job may need about 0.2 GB and this computer has 43.1 GB. Then more.",
        "Note: this computer has 43.1 GB.",
    ),
)
def test_another_sentence_with_the_same_words_is_recorded_as_written(
    line: str, tmp_path: Path
) -> None:
    assert h.human_text(line, tmp_path) == [line]


def test_version_fields_are_tokens_at_any_depth() -> None:
    root = Path("/x")
    one = {"producer": {"engine_version": "1", "registry_version": "2", "cli_version": "3"}}
    two = {"producer": {"engine_version": "7", "registry_version": "8", "cli_version": "9"}}
    assert h.normalize(one, root) == h.normalize(two, root)
    plan_a = "engine_version: 0.28.14\nregistry_version: '1.41.0'\nrows: 4\n"
    plan_b = "engine_version: 0.29.0\nregistry_version: '1.42.0'\nrows: 4\n"
    assert h.scrub_versions(plan_a) == h.scrub_versions(plan_b)
    assert h.scrub_versions(plan_a) != h.scrub_versions(plan_a.replace("rows: 4", "rows: 5"))


def test_a_manifest_that_does_not_verify_fails_the_recorder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-7."""
    session = h.make_session(tmp_path, Shape(), monkeypatch)
    cap = session.invoke(["run", str(PIPELINE), "--evidence-out", "ev.json", "--json"])
    assert cap.exit_code == 0
    path = session.root / "ev.json"
    assert h.project_evidence(path, session.root)["fields"]  # as written, it verifies
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["row_counts"] = {"t1": 999}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(AssertionError, match="manifest_hash"):
        h.project_evidence(path, session.root)


def test_latest_is_this_run_only_when_it_names_the_measured_runs_own_folder() -> None:
    assert h.latest_state(None, "b", "b") == "this_run"
    assert h.latest_state("a", "a", "b") == "unchanged"
    assert h.latest_state("a", "c", "b") == "other"  # moved, but not to this run
    assert h.latest_state(None, "c", "b") == "other"
    assert h.latest_state("a", None, "b") == "absent"
