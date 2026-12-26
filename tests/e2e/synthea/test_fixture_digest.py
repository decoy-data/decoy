"""The committed Synthea subset is exactly what the subset builder wrote, with neutral codes.

`subset.toml` is the builder's own record, so the test walks it: a file that is edited by hand, added
or removed no longer matches. To change the data, build the tier again with
`scripts.qa.corpus.synthea` and commit the whole folder. The sample's clinical codes and terms come
from licensed catalogues, so no such cell may be here.
"""

from __future__ import annotations

import csv
import hashlib
import re
import tomllib

import pytest
import yaml
from scripts.qa.corpus.synthea import CATALOGUE, CLINICAL

from tests.e2e.synthea._support import SMALL

SPEC = tomllib.loads((SMALL / "subset.toml").read_text(encoding="utf-8"))


def test_every_listed_file_has_its_recorded_digest_and_row_count():
    assert SPEC["files"]
    for entry in SPEC["files"]:
        path = SMALL / entry["name"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == entry["sha256"], entry["name"]
        with path.open(encoding="utf-8", newline="") as lines:
            count = sum(1 for _ in csv.reader(lines)) - 1
        assert count == entry["rows"], entry["name"]


def test_no_csv_is_missing_from_the_record():
    names = [entry["name"] for entry in SPEC["files"]]
    assert sorted(names) == sorted(p.name for p in SMALL.glob("*.csv"))


# The columns that hold catalogue text in the source sample, and the only forms they may have here.
CODE, TERM = r"9\d{4}999|C\d{4}", r"term \d{4}"
NEUTRAL = {
    **{(t, c): p for t in ("encounters", *CLINICAL) for c, p in (("CODE", CODE), ("DESCRIPTION", TERM))},
    **{
        (t, c): p
        for t in ("encounters", "medications", "procedures")
        for c, p in (("REASONCODE", CODE), ("REASONDESCRIPTION", TERM))
    },
    ("observations", "UNITS"): r"unit \d{4}",
    ("observations", "VALUE"): r"answer \d{4}|-?\d+(\.\d+)?",
}  # fmt: skip
# Text columns that hold plain words, listed so that a new one gets a decision.
PLAIN = {
    ("encounters", "ENCOUNTERCLASS"): {
        "ambulatory", "emergency", "inpatient", "outpatient", "urgentcare", "wellness",
    },
    ("observations", "TYPE"): {"numeric", "text"},
    ("providers", "SPECIALITY"): {"GENERAL PRACTICE"},
}  # fmt: skip


def _cells(table: str, column: str) -> set[str]:
    with (SMALL / f"{table}.csv").open(encoding="utf-8", newline="") as lines:
        return {row[column] for row in csv.DictReader(lines)} - {""}


@pytest.mark.parametrize(("table", "column"), sorted(NEUTRAL))
def test_a_catalogue_column_holds_only_neutral_forms(table, column):
    form = re.compile(NEUTRAL[table, column])
    assert sum(1 for cell in _cells(table, column) if not form.fullmatch(cell)) == 0
    assert _cells(table, column) or table == "allergies"  # which has no rows


def test_a_text_observation_holds_a_neutral_answer_and_a_numeric_one_a_number():
    with (SMALL / "observations.csv").open(encoding="utf-8", newline="") as lines:
        found = {(r["TYPE"], r["VALUE"].startswith("answer ")) for r in csv.DictReader(lines)}
    assert found == {("text", True), ("numeric", False)}


def test_the_generate_config_lists_only_neutral_forms():
    config = yaml.safe_load((SMALL / "generate.yaml").read_text(encoding="utf-8"))
    listed = {
        (table["name"], column["name"]): column.get("categories", [])
        for table in config["tables"]
        for column in table["generate_columns"]
    }
    for key, form in NEUTRAL.items():
        assert listed[key], key
        assert all(re.fullmatch(form, value) for value in listed[key]), key


def test_every_catalogue_column_is_covered_and_plain_columns_hold_plain_words():
    held = set()
    for entry in SPEC["files"]:
        with (SMALL / entry["name"]).open(encoding="utf-8", newline="") as lines:
            header = next(csv.reader(lines))
        held |= {(entry["name"].removesuffix(".csv"), c) for c in header if c in CATALOGUE}
    assert held == set(NEUTRAL)
    for (table, column), words in PLAIN.items():
        assert _cells(table, column) <= words


def test_the_licence_and_the_notice_travel_with_the_data():
    assert "Apache License" in (SMALL / "LICENSE").read_text(encoding="utf-8")
    notice = (SMALL / "NOTICE").read_text(encoding="utf-8")
    assert SPEC["source_sha256"] in notice
    assert "The MITRE Corporation" in notice
