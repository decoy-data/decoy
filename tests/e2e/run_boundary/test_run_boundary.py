"""The run boundary corpus: every scenario still gives the record on file (P0-1).

To re-record after a reviewed change of behavior, run these tests with `RECORD_RUN_BOUNDARY=1`
and `-s`. Each record is printed between `RECORD <name>` and `END RECORD` lines (a test node keeps
no files), and `scripts/dev/record_run_boundary.py LOG` writes them to `records/`. The diff in
git is what the budget of the slice must cover.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.run_boundary import _scenarios as sc

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the strict stages are POSIX only"),
    pytest.mark.usefixtures("force_absent_companion"),
]
RECORDING = bool(os.environ.get("RECORD_RUN_BOUNDARY"))


def record_path(name: str) -> Path:
    return sc.RECORD_DIR / f"{name}.json"


def check_or_write(name: str, record: dict[str, Any]) -> None:
    path = record_path(name)
    if RECORDING:
        sys.stdout.write(f"\nRECORD {name}\n{sc.dump(record)}END RECORD\n")
        return
    assert path.is_file(), f"no record on file for {name}"
    assert path.read_text(encoding="utf-8") == sc.dump(record), (
        f"{name} no longer matches its record"
    )


@pytest.mark.parametrize("scenario", sc.SCENARIOS, ids=lambda s: s.name)
def test_scenario_matches_its_record(
    scenario: sc.Scenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = sc.record_scenario(scenario, tmp_path, monkeypatch)
    scenario.witness(record)  # the scenario reaches the path it is named for
    check_or_write(scenario.name, record)


def test_compile_output_matches_its_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = sc.record_compile(tmp_path, monkeypatch)
    for kind, artifact in record["artifacts"].items():
        assert artifact["exit_code"] == 0, kind
    check_or_write("compile_output_no_key", record)


def test_records_and_scenarios_agree() -> None:
    """No scenario without a record, no record without a scenario (a stale file hides a diff)."""
    if RECORDING:
        pytest.skip("recording")
    names = {s.name for s in sc.SCENARIOS} | {"compile_output_no_key"}
    assert len(names) == len(sc.SCENARIOS) + 1, "a scenario name is used twice"
    on_file = {p.stem for p in sc.RECORD_DIR.glob("*.json")}
    assert on_file == names
