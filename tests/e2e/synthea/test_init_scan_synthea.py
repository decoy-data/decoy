"""`decoy scan` and `decoy init` over the Synthea subset.

Both are best effort: `init` writes a scaffold that a person reviews. The scan test is a floor, so a
new detection does not fail it. The init tests pin what `init` proposes today, mask the subset with
the reviewed scaffold and check the cells and the printed text with the QA invariants.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from scripts.qa.invariants import i1_leaks, i7_errors

from decoy._config_file import load_pipeline
from tests.e2e.f31_canary._harness import run_command
from tests.e2e.init_scan.conftest import clear_marks
from tests.e2e.synthea._support import (
    NATIVE_ARGS,
    RULES,
    SMALL,
    TABLES,
    MaskRun,
    capture_leaks,
    erased_cells,
    header,
    new_project,
    replaced_values,
    rows,
)
from tests.keyed_secret import TEST_MASK_SECRET
from tests.run_outputs import latest_output

CSV = tuple(f"{t}.csv" for t in TABLES)
# The engine's window when a date_shift names none. It includes 0; with this secret and these
# dates no shift lands there.
DEFAULT_SHIFT_DAYS = 365
# The columns of `patients` that a scan should at least flag.
FLAGGED = ("BIRTHDATE",)
NOT_FLAGGED = ("FIRST", "LAST", "MAIDEN", "SSN", "ADDRESS", "CITY", "ZIP")
# Every proposal that is not `redact`, the safe default for a column the scan did not recognise.
PROPOSED = {
    "organizations": {"ZIP": "truncate", "PHONE": "faker", "UTILIZATION": "hash"},
    "providers": {"ZIP": "truncate", "UTILIZATION": "hash"},
    "payers": {
        "NAME": "faker", "PHONE": "faker", "COVERED_ENCOUNTERS": "truncate",
        "COVERED_PROCEDURES": "hash", "COVERED_IMMUNIZATIONS": "hash", "UNIQUE_CUSTOMERS": "hash",
        "MEMBER_MONTHS": "truncate",
    },
    "patients": {"BIRTHDATE": "date_shift", "DEATHDATE": "date_shift"},
    "encounters": {"START": "date_shift", "STOP": "date_shift"},
    "conditions": {"START": "date_shift", "STOP": "date_shift"},
    "medications": {"START": "date_shift", "STOP": "date_shift"},
    "observations": {"DATE": "date_shift", "CODE": "truncate"},
    "procedures": {"DATE": "date_shift"},
    "immunizations": {"DATE": "date_shift"},
}  # fmt: skip
# The columns that the subset's own mask pipeline replaces. A reviewed scaffold must replace them.
SENSITIVE = {
    table: [name for name, rule in rules.items() if rule.strategy != "passthrough"]
    for table, rules in RULES.items()
}


@pytest.fixture(scope="module")
def scanned(tmp_path_factory) -> dict[str, dict[str, Any]]:
    """The fields of the saved scan of `patients`, by name."""
    root = tmp_path_factory.mktemp("scan")
    project = new_project(root, "patients.csv")
    run = run_command(
        ["scan", "patients.csv", "--has-header", "--rows", "0", "-o", "scan.json"], root
    )
    assert run.returncode == 0
    (table,) = json.loads((project / "scan.json").read_text(encoding="utf-8"))["tables"]
    return {field["name"]: field for field in table["fields"]}


@pytest.mark.parametrize("column", FLAGGED)
def test_the_scan_flags_the_column(scanned, column):
    assert scanned[column]["pii_candidate"]


@pytest.mark.xfail(
    strict=True,
    reason="the default detectors do not flag Synthea's name, SSN and address columns: the "
    "headers FIRST, LAST and MAIDEN have no name hint, the SSNs use the never-issued area 999, "
    "and the street, city and ZIP values score below the candidate threshold",
)
@pytest.mark.parametrize("column", NOT_FLAGGED)
def test_the_scan_flags_the_identity_column(scanned, column):
    assert scanned[column]["pii_candidate"]


@dataclass(frozen=True)
class RoundTrip:
    ran: MaskRun  # the run of the reviewed scaffold
    scaffold: str = field(repr=False)
    marked_code: int  # `validate config` on the file as written
    marked: dict[str, Any] = field(repr=False)
    reviewed: dict[str, Any] = field(repr=False)  # the reviewed pipeline
    codes: tuple[int, int, int]  # init, validate, run
    other_output: str = field(repr=False)  # everything init and validate printed


@pytest.fixture(scope="module")
def trip(tmp_path_factory) -> RoundTrip:
    root = tmp_path_factory.mktemp("init")
    project = new_project(root, *CSV)
    inputs = {name: (project / name).read_bytes() for name in CSV}
    init = run_command(["init", *CSV, "--has-header", "-o", "p.decoy", "--json"], root)
    scaffold = (project / "p.decoy").read_text(encoding="utf-8")
    marked = run_command(["validate", "config", "p.decoy", "--json"], root)
    (project / "reviewed.decoy").write_text(clear_marks(scaffold), encoding="utf-8")
    env = {"DECOY_MASK_SECRET": TEST_MASK_SECRET}
    valid = run_command(["validate", "config", "reviewed.decoy", "--json"], root, env)
    ran = run_command(["run", "reviewed.decoy", "--json", *NATIVE_ARGS], root, env)
    printed = (init.stdout, init.stderr, marked.stdout, marked.stderr, valid.stdout, valid.stderr)
    return RoundTrip(
        MaskRun(project, ran.returncode, inputs, ran.stdout.decode(), ran.stderr.decode()),
        scaffold,
        marked.returncode,
        json.loads(marked.stdout),
        load_pipeline(project / "reviewed.decoy").config,
        (init.returncode, valid.returncode, ran.returncode),
        b"".join(printed).decode(),
    )


def columns(pipeline: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    return {t["name"]: {c["name"]: c for c in t["columns"]} for t in pipeline["tables"]}


def test_an_unreviewed_scaffold_is_refused(trip):
    assert trip.codes[0] == 0
    assert trip.marked_code != 0
    assert "lang.unreviewed" in {m["code"] for m in trip.marked["messages"]}


def test_init_proposes_the_expected_strategies(trip):
    proposed = columns(trip.reviewed)
    assert set(proposed) == set(TABLES)
    for table in TABLES:
        have = {name: column["strategy"] for name, column in proposed[table].items()}
        names = header((SMALL / f"{table}.csv").read_bytes())
        want = {name: PROPOSED.get(table, {}).get(name, "redact") for name in names}
        assert have == want, table


def test_the_reviewed_scaffold_validates_and_runs(trip):
    assert trip.codes == (0, 0, 0)


def test_no_sensitive_cell_survives_the_reviewed_scaffold(trip):
    proposed = columns(trip.reviewed)
    outputs = {
        t: rows(latest_output(trip.ran.project, f"{t}.masked.csv").read_bytes()) for t in TABLES
    }
    assert erased_cells(trip.ran.source, outputs) == []
    for table, names in SENSITIVE.items():
        rules = {}
        for name in names:
            column = proposed[table][name]
            assert column["strategy"] in ("redact", "date_shift"), (table, name)
            window = DEFAULT_SHIFT_DAYS if column["strategy"] == "date_shift" else None
            assert "min_days" not in column.get("provider_config", {}), (table, name)
            rules[name] = i1_leaks.Rule(column["strategy"], range=window)
        assert i1_leaks.check_cells(table, rules, trip.ran.source[table], outputs[table]) == []


def test_no_sensitive_source_value_is_in_the_text_or_the_records(trip, record_property):
    values = replaced_values(trip.ran.source)
    record_property("refusal_values", len(values))
    assert capture_leaks(trip.ran, values) == []
    texts = {"stdout": trip.scaffold + trip.other_output}
    assert i7_errors.check_text(texts, [], None, values) == []
