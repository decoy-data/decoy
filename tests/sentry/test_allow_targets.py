"""BD-C1: four CLI allow lists are pinned at the target the burndown ledger set for them.

Each list holds sites of another kind than the one its owner helper serves, so none moves. The
targets are the live counts, which are at or below the ledger's. A list may only shrink: the
count assertion below moves down with it, and an added key fails here before the ratchet sees it.
A seeded direct site still fails each guard.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry._ratchet import load_allowlist
from tests.sentry.io_policy import _yaml_load_sites as yaml_sites
from tests.sentry.io_policy import test_target_writes as target_writes
from tests.sentry.scan import test_one_scan_call as scan_call
from tests.sentry.test_csv_read_choke_point import ALLOWLIST as CSV_ALLOWLIST
from tests.sentry.test_csv_read_choke_point import _tally as csv_tally

# Ledger: csv-read 1, scan-call 1, target-writes 1, config-load 11. The scan and config lists
# are already below it (a deleted init scan, two removed readers).
CSV_TARGET = {"cli/gen/_fit.py::read_fit_csv"}
SCAN_TARGET: set[str] = set()
TARGET_WRITES_TARGET = {"api.py::_stage_source_entry"}
CONFIG_LOAD_TARGET = {
    "_source_positions.py::YamlPositionIndex.from_text::1",
    "ci/manifest.py::_parse::1",
    "cli/demo.py::_run_v2_mask::1",
    "cli/init.py::_print_keyed_hint::1",
    "cli/init.py::_template_path::1",
    "cli/io/_project.py::_parse_marker::1",
    "cli/plan.py::render_plan_artifact::1",
    "cli/report/_fidelity.py::_fidelity::1",
    "cli/scanning/_layout.py::_parse_layout::1",
}


def test_each_allow_list_equals_its_target() -> None:
    assert {f"{a.file}::{a.function}" for a in CSV_ALLOWLIST} == CSV_TARGET
    assert set(load_allowlist("scan-call-allow")) == SCAN_TARGET
    assert set(load_allowlist("target-writes-allow")) == TARGET_WRITES_TARGET
    assert set(load_allowlist("config-load-allow")) == CONFIG_LOAD_TARGET


def test_no_config_load_site_is_a_pipeline_config_reader() -> None:
    for entry in load_allowlist("config-load-allow").values():
        assert entry["reason"].split(": ", 1)[0] in {
            "CI manifest",
            "source index",
            "policy file",
            "fixed-width layout file",
            "CLI-written text",
            "user-editable project marker",
        }


def test_a_seeded_direct_csv_read_still_fails(tmp_path: Path) -> None:
    pkg = tmp_path / "cli"
    pkg.mkdir()
    (pkg / "seed.py").write_text(
        "import pandas as pd\ndef load(p):\n    return pd.read_csv(p)\n", encoding="utf-8"
    )
    assert set(csv_tally(tmp_path)) - {(a.file, a.function) for a in CSV_ALLOWLIST} == {
        ("cli/seed.py", "load")
    }


def test_a_seeded_direct_scan_call_still_fails() -> None:
    found = scan_call.hits(
        "from decoy_engine import scan_sources\ndef f():\n    scan_sources({})\n"
    )
    seeded = {f"cli/seed.py::{s}" for s in found}
    assert "cli/seed.py::f" in seeded
    assert seeded - set(scan_call.ALLOWED) == seeded


def test_a_seeded_direct_target_write_still_fails(tmp_path: Path) -> None:
    pkg = tmp_path / "cli"
    pkg.mkdir()
    (pkg / "seed.py").write_text(
        "import pyarrow.parquet as pq\ndef save(t, p):\n    pq.write_table(t, p)\n",
        encoding="utf-8",
    )
    assert set(target_writes._tally(tmp_path)) - set(target_writes._allowed()) == {
        ("cli/seed.py", "save")
    }


def test_a_seeded_direct_config_load_still_fails() -> None:
    seeded = yaml_sites.sites_in_source(
        "import yaml\ndef f(p):\n    return yaml.safe_load(p.read_text())\n", "cli/seed.py"
    )
    assert seeded - set(load_allowlist("config-load-allow")) == {"cli/seed.py::f::1"}
