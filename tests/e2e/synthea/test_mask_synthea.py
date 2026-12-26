"""`decoy run` masks a small, linked, realistic Synthea subset and keeps its promises.

The module masks the subset three times: twice with one secret, each in a fresh project, and once
with another secret. Each check of one run reads all three. The controls at the end plant a defect, or
a harmless overlap, and show that the same checks tell them apart.
"""

from __future__ import annotations

import csv
import datetime
import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from scripts.qa.corpus.synthea import CLINICAL, REGISTRY
from scripts.qa.invariants import (
    Violation,
    i2_foreign_keys,
    i3_repeat,
    i4_rows,
    i5_schema,
)
from scripts.qa.sweep import NothingRead

from tests.e2e.synthea._support import (
    NATIVE,
    OTHER_SECRET,
    RULES,
    TABLES,
    Data,
    MaskRun,
    assert_succeeded,
    capture_leaks,
    cell_leaks,
    erased_cells,
    header,
    kind_of,
    mask_run,
    replaced_values,
)
from tests.node_opt_in import OPT_IN

# Every replaced column whose output must depend on the mask secret. `redact` uses no secret.
KEYED = {
    "patients": (
        "Id", "FIRST", "LAST", "MAIDEN", "SSN", "DRIVERS", "BIRTHDATE", "DEATHDATE", "ADDRESS",
        "CITY", "ZIP",
    ),
    "encounters": ("Id", "PATIENT", "START", "STOP"),
    **{table: ("PATIENT", "ENCOUNTER") for table in CLINICAL},
}  # fmt: skip
UNKEYED = {("patients", "PASSPORT")}
# The subset has no allergy rows, so these keyed columns have no cell to compare.
NO_CELLS = {("allergies", "PATIENT"), ("allergies", "ENCOUNTER")}
# The engine's strategy-by-route table: `hash`, `fpe` and `date_shift` have a compiled kernel here.
ROUTE, KERNEL = "sequential", True


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> MaskRun:
    return mask_run(tmp_path_factory.mktemp("base"))


@pytest.fixture(scope="module")
def again(tmp_path_factory) -> MaskRun:
    return mask_run(tmp_path_factory.mktemp("again"))


@pytest.fixture(scope="module")
def other(tmp_path_factory) -> MaskRun:
    return mask_run(tmp_path_factory.mktemp("other"), secret=OTHER_SECRET)


@pytest.fixture(params=["base", "again", "other"])
def run(request) -> MaskRun:
    """Each of the three runs, for a check that holds whatever the secret is."""
    return request.getfixturevalue(request.param)


def foreign_key_leaks(source: Data, output: Data) -> list[Violation]:
    return [
        violation
        for table in REGISTRY
        for key in table.foreign_keys
        for violation in i2_foreign_keys.check_fk(
            "fail", table.name, source[key.parent], source[table.name], output[key.parent],
            output[table.name], ["Id"], [key.column],
        )
    ]  # fmt: skip


def wrong_parents(source: Data, output: Data) -> list[str]:
    """Children whose key is not the masked key of their own parent, or null when the source is. A
    key that names another real parent still joins, so I2 cannot see it."""
    found = []
    for table in REGISTRY:
        for key in table.foreign_keys:
            pairs = zip(source[key.parent], output[key.parent], strict=True)
            masked = {None: None} | {before["Id"]: after["Id"] for before, after in pairs}
            children = zip(source[table.name], output[table.name], strict=True)
            found += [
                f"{table.name}/{key.column}/{i}"
                for i, (before, after) in enumerate(children)
                if after[key.column] != masked[before[key.column]]
            ]
    return found


def merged_parents(source: Data, output: Data) -> list[str]:
    """Parent rows whose masked key is null or belongs to another parent. Every child of such a row
    still has the key that its parent has, so the other two checks cannot see it."""
    found = []
    for table in REGISTRY:
        if not table.primary_key:
            continue
        owners: dict[object, object] = {}
        pairs = zip(source[table.name], output[table.name], strict=True)
        for i, (before, after) in enumerate(pairs):
            masked, own = after[table.primary_key], before[table.primary_key]
            if masked is None or owners.setdefault(masked, own) != own:
                found.append(f"{table.name}/{table.primary_key}/{i}")
    return found


def test_the_run_succeeds_and_says_so(run):
    assert_succeeded(run)


def test_every_foreign_key_still_joins_its_own_parent_and_null_keys_stay_null(run):
    found = foreign_key_leaks(run.source, run.output)
    assert found == []
    strays = wrong_parents(run.source, run.output) + merged_parents(run.source, run.output)
    assert strays == []
    nulls = sum(row["ENCOUNTER"] is None for row in run.source["observations"])
    assert nulls > 0


def test_no_replaced_cell_keeps_its_source_value_or_loses_it(run):
    names = [row[c] for row in run.source["patients"] for c in ("FIRST", "LAST", "MAIDEN")]
    assert all(name[-1].isdigit() for name in names if name)  # what `Rule.marked` relies on
    found = cell_leaks(run.source, run.output)
    assert found == []
    erased = erased_cells(run.source, run.output)
    assert erased == []


def test_a_passthrough_cell_is_exact(run):
    for table in TABLES:
        for column, rule in RULES[table].items():
            if rule.strategy == "passthrough":
                pairs = zip(run.source[table], run.output[table], strict=True)
                changed = [i for i, (a, b) in enumerate(pairs) if a[column] != b[column]]
                assert changed == [], f"{table}.{column}"


def test_no_replaced_source_value_is_in_the_output_text_or_the_records(run, record_property):
    values = replaced_values(run.source)
    record_property("refusal_values", len(values))
    found = capture_leaks(run, values)
    assert found == []


def test_the_same_secret_gives_the_same_files_and_result(base, again):
    assert_succeeded(again)
    assert base.envelope["result"]["invocation_id"] != again.envelope["result"]["invocation_id"]
    found = i3_repeat.compare(base.files, again.files)
    found += i3_repeat.compare_results(base.envelope, again.envelope)
    assert found == []


def test_another_secret_changes_every_keyed_column(base, other):
    assert_succeeded(other)
    same = set()
    for table, columns in KEYED.items():
        for column in columns:
            pairs = [
                (one[column], two[column])
                for one, two in zip(base.output[table], other.output[table], strict=True)
            ]
            assert [a is None for a, _ in pairs] == [b is None for _, b in pairs]
            if all(a == b for a, b in pairs):
                same.add((table, column))
    assert same == NO_CELLS
    assert not any(base.source[table] for table, _ in NO_CELLS)


def test_the_keyed_list_names_every_replaced_column():
    replaced = {
        (table, column)
        for table, rules in RULES.items()
        for column, rule in rules.items()
        if rule.strategy != "passthrough"
    }
    keyed = {(table, column) for table, columns in KEYED.items() for column in columns}
    assert replaced == keyed | UNKEYED
    assert all(RULES[table][column].strategy == "redact" for table, column in UNKEYED)


def test_rows_and_columns_are_all_there(run):
    reported = {table["name"]: table for table in run.envelope["result"]["tables"]}
    for table in TABLES:
        source, output = run.source[table], run.output[table]
        errors = reported[table]["row_errors"] or 0
        rows_in, rows_out = len(source), len(output)
        assert i4_rows.check_mask(table, rows_in, rows_out, 0, errors) == []
        assert reported[table]["rows_out"] == rows_out
        blobs = run.inputs[f"{table}.csv"], run.files[f"{table}.csv"]
        want, have = (
            [(name, kind_of([row[name] for row in rows])) for name in header(blob)]
            for blob, rows in zip(blobs, (source, output), strict=True)
        )
        assert i5_schema.check_schema(table, want, have) == []


@pytest.mark.skipif(not NATIVE, reason=f"needs the native companion: set {OPT_IN}=1 to run it")
def test_the_compiled_kernel_ran(base):
    route = base.envelope["result"]["route"]
    reported = "compiled_kernel_ran" in route
    assert reported, "the pinned engine does not report compiled_kernel_ran"
    mode, kernel = route["execution_mode"], route["compiled_kernel_ran"]
    assert (mode, kernel) == (ROUTE, KERNEL)
    assert type(kernel) is bool


# Controls --------------------------------------------------------------------------------------


def test_a_broken_join_is_an_orphan_at_its_row(base):
    encounters = [dict(row) for row in base.output["encounters"]]
    encounters[3]["PATIENT"] = "no-such-patient"
    found = foreign_key_leaks(base.source, {**base.output, "encounters": encounters})
    assert [(v.coordinate, v.kind) for v in found] == [("encounters/PATIENT/3", "orphan")]


def test_a_key_of_another_patient_is_found_at_its_row(base):
    encounters = [dict(row) for row in base.output["encounters"]]
    mine = encounters[3]["PATIENT"]
    encounters[3]["PATIENT"] = next(
        row["Id"] for row in base.output["patients"] if row["Id"] != mine
    )
    output = {**base.output, "encounters": encounters}
    joins, strays = foreign_key_leaks(base.source, output), wrong_parents(base.source, output)
    assert (joins, strays) == ([], ["encounters/PATIENT/3"])


def test_two_patients_with_one_masked_id_are_found(base):
    first, second = (base.output["patients"][i]["Id"] for i in (0, 1))
    output = {
        table: [{c: first if v == second else v for c, v in row.items()} for row in rows]
        for table, rows in base.output.items()
    }
    joins, strays = foreign_key_leaks(base.source, output), wrong_parents(base.source, output)
    assert (joins, strays) == ([], [])
    merged = merged_parents(base.source, output)
    assert merged == ["patients/Id/1"]


def _with_ssn(output: Data, ssns: dict[int, object]) -> Data:
    patients = [{**row, "SSN": ssns.get(i, row["SSN"])} for i, row in enumerate(output["patients"])]
    return {**output, "patients": patients}


def test_one_erased_ssn_is_found_at_its_row(base):
    erased = erased_cells(base.source, _with_ssn(base.output, {2: None}))
    assert erased == ["patients/SSN/2"]


def test_source_ssns_under_another_secret_are_found(other):
    ssns = {i: row["SSN"] for i, row in enumerate(other.source["patients"])}
    found = cell_leaks(other.source, _with_ssn(other.output, ssns))
    rows = [(v.coordinate, v.kind) for v in found]
    assert rows == [(f"patients/SSN/{i}", "same-row") for i in ssns]


def _pass_the_ssn_through(project: Path) -> None:
    config = yaml.safe_load((project / "mask.yaml").read_text(encoding="utf-8"))
    (patients,) = (t for t in config["tables"] if t["name"] == "patients")
    at = [c["name"] for c in patients["columns"]].index("SSN")
    patients["columns"][at] = {"name": "SSN", "strategy": "passthrough"}
    (project / "mask.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def test_an_unmasked_ssn_is_found_in_its_own_row(tmp_path):
    run = mask_run(tmp_path, edit=_pass_the_ssn_through)
    assert_succeeded(run)
    rows = [i for i, row in enumerate(run.source["patients"]) if row["SSN"]]
    assert rows
    found = {(v.surface, v.coordinate, v.kind) for v in cell_leaks(run.source, run.output)}
    assert found == {("output-data-files", f"patients/SSN/{i}", "same-row") for i in rows}


def _set_cell(path: Path, column: str, value: str) -> None:
    with path.open(encoding="utf-8", newline="") as lines:
        rows = list(csv.reader(lines))
    rows[1][rows[0].index(column)] = value
    with path.open("w", encoding="utf-8", newline="") as out:
        csv.writer(out, lineterminator="\n").writerows(rows)


def _name_a_hospital_after_the_city(project: Path) -> None:
    _set_cell(project / "patients.csv", "CITY", "Boston")
    _set_cell(project / "organizations.csv", "NAME", "Boston Medical Center")


def test_a_kept_cell_may_hold_a_replaced_city_name(tmp_path):
    run = mask_run(tmp_path, edit=_name_a_hospital_after_the_city)
    assert_succeeded(run)
    replaced = run.output["patients"][0]["CITY"] != "Boston"
    kept = run.output["organizations"][0]["NAME"] == "Boston Medical Center"
    assert (replaced, kept) == (True, True)
    found = cell_leaks(run.source, run.output) + capture_leaks(run, replaced_values(run.source))
    assert found == []


@pytest.mark.parametrize(("sign", "kinds"), [(1, []), (-1, ["shift-range"])])
def test_a_shifted_date_may_equal_the_date_of_another_row_inside_its_window(base, sign, kinds):
    starts = [datetime.date.fromisoformat(r["START"][:10]) for r in base.source["encounters"]]
    rule = RULES["encounters"]["START"]
    at, twin = next(
        (i, j)
        for i, one in enumerate(starts)
        for j, two in enumerate(starts)
        if rule.least <= sign * (two - one).days <= rule.range
    )
    encounters = [dict(row) for row in base.output["encounters"]]
    encounters[at]["START"] = base.source["encounters"][twin]["START"]
    found = cell_leaks(base.source, {**base.output, "encounters": encounters})
    assert [v.kind for v in found] == kinds


def test_one_changed_byte_names_its_file(base):
    changed = bytearray(base.files["conditions.csv"])
    changed[-3] ^= 1
    found = i3_repeat.compare(base.files, {**base.files, "conditions.csv": bytes(changed)})
    assert [(v.coordinate, v.kind) for v in found] == [("conditions.csv/-/-", "differs")]


def _ascii_name(base: MaskRun) -> str:
    return next(row["LAST"] for row in base.source["patients"] if row["LAST"].isascii())


def _accented_name(base: MaskRun) -> str:
    return next(row["FIRST"] for row in base.source["patients"] if not row["FIRST"].isascii())


def _zip_code(base: MaskRun) -> str:
    return next(row["ZIP"] for row in base.source["patients"] if row["ZIP"])


@pytest.mark.parametrize("pick", [_ascii_name, _accented_name, _zip_code])
@pytest.mark.parametrize("write", [str, json.dumps], ids=["plain", "json"])
@pytest.mark.parametrize("surface", ["stdout", "stderr"])
def test_a_source_value_in_the_output_text_is_found(base, surface, write, pick):
    leaky = replace(base, **{surface: write(f"row {pick(base)}")})
    found = capture_leaks(leaky, replaced_values(base.source))
    assert [v.surface for v in found] == [surface]


def test_a_source_value_in_a_library_record_is_found(base):
    record = json.loads(base.records["evidence"])
    record["payload"]["note"] = base.source["patients"][0]["SSN"]
    leaky = replace(base)  # a new object, so `base` keeps the records it read
    leaky.records["evidence"] = json.dumps(record)
    found = capture_leaks(leaky, replaced_values(base.source))
    assert [v.surface for v in found] == ["evidence-manifests"]


def test_an_empty_refusal_set_is_not_a_pass(base):
    with pytest.raises(NothingRead):
        capture_leaks(base, set())
