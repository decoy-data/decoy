"""`decoy scan` and `decoy init` over the Synthea subset.

Both are best effort: `init` writes a scaffold that a person reviews. The scan test is a floor, so a
new detection does not fail it. The init tests pin what `init` proposes today, mask the subset with
the reviewed scaffold and check the cells and the printed text with the QA invariants.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import pytest
from scripts.qa.invariants import i1_leaks, i7_errors

from decoy.lang import lower_text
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
FLAGGED = ("BIRTHDATE", "ADDRESS", "ZIP")
NOT_FLAGGED = ("FIRST", "LAST", "MAIDEN", "SSN", "CITY")
# Every proposal that is not `redact`, the safe default for a column the scan did not recognise.
# `Id` is hashed by its name. The count and code columns are hashed because only their values
# look like a code.
PROPOSED = {
    "organizations": {
        "Id": "hash", "ZIP": "geo_generalize", "PHONE": "faker", "UTILIZATION": "hash",
    },
    "providers": {"Id": "hash", "ZIP": "geo_generalize", "UTILIZATION": "hash"},
    "payers": {
        "Id": "hash", "ZIP": "geo_generalize", "NAME": "faker", "PHONE": "faker",
        "COVERED_ENCOUNTERS": "hash",
        "COVERED_PROCEDURES": "hash", "COVERED_IMMUNIZATIONS": "hash", "UNIQUE_CUSTOMERS": "hash",
        "MEMBER_MONTHS": "hash",
    },
    "patients": {
        "Id": "hash", "BIRTHDATE": "date_shift", "DEATHDATE": "date_shift", "ZIP": "geo_generalize",
    },
    "encounters": {"CODE": "hash", "Id": "hash", "START": "date_shift", "STOP": "date_shift"},
    "allergies": {"CODE": "hash"},
    "conditions": {"CODE": "hash", "START": "date_shift", "STOP": "date_shift"},
    "medications": {"CODE": "hash", "START": "date_shift", "STOP": "date_shift"},
    "observations": {"DATE": "date_shift", "CODE": "hash"},
    "procedures": {"CODE": "hash", "DATE": "date_shift"},
    "immunizations": {"CODE": "hash", "DATE": "date_shift"},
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
    code = run.returncode
    assert code == 0
    (table,) = json.loads((project / "scan.json").read_text(encoding="utf-8"))["tables"]
    return {field["name"]: field for field in table["fields"]}


def test_the_scan_reports_a_verdict_for_each_identity_column(scanned):
    verdicts = {
        name: type(scanned.get(name, {}).get("pii_candidate")) for name in FLAGGED + NOT_FLAGGED
    }
    assert verdicts == dict.fromkeys(FLAGGED + NOT_FLAGGED, bool)


@pytest.mark.parametrize("column", FLAGGED)
def test_the_scan_flags_the_column(scanned, column):
    assert scanned[column]["pii_candidate"] is True


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the default detectors do not flag Synthea's name, SSN and city columns: the "
    "headers FIRST, LAST and MAIDEN have no name hint, the SSNs use the never-issued area 999, "
    "and the city values score below the candidate threshold",
)
@pytest.mark.parametrize("column", NOT_FLAGGED)
def test_the_scan_flags_the_identity_column(scanned, column):
    assert scanned[column]["pii_candidate"] is True


@dataclass(frozen=True)
class RoundTrip:
    ran: MaskRun  # the run of the reviewed scaffold
    scaffold: str = field(repr=False)
    marked_code: int  # `validate config` on the file as written
    marked: dict[str, Any] = field(repr=False)
    proposed: dict[str, Any] = field(repr=False)  # the scaffold's own mappings, marks and all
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
        lower_text(scaffold).config,
        (init.returncode, valid.returncode, ran.returncode),
        b"".join(printed).decode(),
    )


def columns(pipeline: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    return {t["name"]: {c["name"]: c for c in t["columns"]} for t in pipeline["tables"]}


def expected(table: str) -> dict[str, str]:
    """The strategy `init` should propose for each column of `table`."""
    names = header((SMALL / f"{table}.csv").read_bytes())
    return {name: PROPOSED.get(table, {}).get(name, "redact") for name in names}


def test_an_unreviewed_scaffold_is_refused(trip):
    init_code = trip.codes[0]
    assert init_code == 0
    refused = trip.marked_code
    assert refused != 0
    codes = {m["code"] for m in trip.marked["messages"]}
    assert "lang.unreviewed" in codes


def test_init_proposes_the_expected_strategies(trip):
    proposed = columns(trip.proposed)
    assert set(proposed) == set(TABLES)
    for table in TABLES:
        have = {name: column["strategy"] for name, column in proposed[table].items()}
        assert have == expected(table), table


def test_the_reviewed_scaffold_validates_and_runs(trip):
    codes = trip.codes
    assert codes == (0, 0, 0)


def rule(strategy: str, options: dict[str, Any]) -> i1_leaks.Rule:
    if strategy == "date_shift":
        assert "min_days" not in options and "max_days" not in options
        return i1_leaks.Rule(strategy, range=DEFAULT_SHIFT_DAYS)
    if strategy == "geo_generalize":
        assert options == {"type": "zip", "cascade": ["zip3", "suppress"]}
        return i1_leaks.Rule("truncate", prefix=3)
    return i1_leaks.Rule(strategy)


def test_every_proposed_replacement_holds_in_the_output(trip):
    """A reviewer who accepts the scaffold gets each of its columns replaced, not only the ones
    the subset's mask pipeline names."""
    proposed = columns(trip.proposed)
    outputs = {
        t: rows(latest_output(trip.ran.project, f"{t}.masked.csv").read_bytes()) for t in TABLES
    }
    rules = {
        table: {
            name: rule(strategy, proposed[table][name].get("provider_config", {}))
            for name, strategy in expected(table).items()
        }
        for table in TABLES
    }
    erased = set(erased_cells(trip.ran.source, outputs, rules))
    # A ZIP rule empties a cell that is no 5 or 9 digit ZIP code, such as one without its zero.
    unreadable = {
        f"{table}/ZIP/{i}"
        for table in TABLES
        if "ZIP" in rules[table]
        for i, row in enumerate(trip.ran.source[table])
        if row["ZIP"] and not re.fullmatch(r"[0-9]{5}(-[0-9]{4})?", row["ZIP"])
    }
    assert erased == unreadable
    for table in TABLES:
        kept = [i for i in range(len(outputs[table])) if f"{table}/ZIP/{i}" not in unreadable]
        source, output = ([data[table][i] for i in kept] for data in (trip.ran.source, outputs))
        found = i1_leaks.check_cells(table, rules[table], source, output)
        assert found == []


def test_no_column_of_the_mask_pipeline_is_proposed_to_be_kept(trip):
    proposed = columns(trip.proposed)
    weak = [
        (table, name)
        for table, names in SENSITIVE.items()
        for name in names
        if proposed[table][name]["strategy"]
        not in ("redact", "date_shift", "hash", "geo_generalize")
    ]
    assert weak == []


def test_no_sensitive_source_value_is_in_the_text_or_the_records(trip, record_property):
    values = replaced_values(trip.ran.source)
    record_property("refusal_values", len(values))
    in_run = capture_leaks(trip.ran, values)
    assert in_run == []
    texts = {"stdout": trip.scaffold + trip.other_output}
    in_scaffold = i7_errors.check_text(texts, [], None, values)
    assert in_scaffold == []
