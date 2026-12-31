"""The output checks of prod-sim: each one is given a planted defect, and a clean run passes."""

from __future__ import annotations

import csv
import decimal
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.qa.invariants import i1_leaks
from scripts.qa.prodsim import _isolation, _outputs
from scripts.qa.sweep import RefusalSet
from tests.unit.qa.prodsim._stub import (
    SOURCE_VALUE,
    failed,
    failed_jobs,
    results,
    start,
)

FILES = {"patients": "patients.csv", "visits": "visits.parquet"}
PATIENT_COLUMNS = [
    {"name": "Id", "strategy": "hash"},
    {"name": "LAST", "strategy": "faker", "provider": "person_last_name"},
    {"name": "CITY", "strategy": "passthrough"},
]
VISIT_COLUMNS = [
    {"name": "PATIENT", "strategy": "hash"},
    {"name": "NOTE", "strategy": "passthrough"},
]
MASK: dict[str, Any] = {
    "sources": {"patients": {"path": "./patients.csv"}, "visits": {"path": "./visits.csv"}},
    "tables": [
        {"name": "patients", "columns": PATIENT_COLUMNS},
        {"name": "visits", "columns": VISIT_COLUMNS},
    ],
    "relationships": [
        {
            "parent": {"table": "patients", "columns": ["Id"]},
            "children": [{"table": "visits", "columns": ["PATIENT"]}],
            "orphan_policy": "fail",
        }
    ],
}


def people(*rows: tuple[str, str, str]) -> list[dict[str, str]]:
    return [{"Id": ident, "LAST": last, "CITY": city} for ident, last, city in rows]


def visits(*patients: str, column: str = "PATIENT", notes: str = "ab") -> dict[str, Any]:
    return {"visits": [{column: p, "NOTE": n} for p, n in zip(patients, notes, strict=False)]}


SOURCE = {"patients": people(("p-one", "Ash1", "Lyn"), ("p-two", "Elm2", "Ayer"))}
SOURCE |= visits("p-one", "p-two")
MASKED = {"patients": people(("m-one", "Oak", "Lyn"), ("m-two", "Fir", "Ayer"))}
MASKED |= visits("m-one", "m-two")


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path.parent.mkdir(exist_ok=True)
    if path.suffix == ".parquet":
        table = pa.Table.from_pylist(rows)
        fields = [  # the writer states 38 digits for a decimal, whatever its values need
            field.with_type(pa.decimal128(38, field.type.scale))
            if pa.types.is_decimal(field.type)
            else field
            for field in table.schema
        ]
        pq.write_table(table.cast(pa.schema(fields)), path)
        return
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerows([list(rows[0]), *(list(row.values()) for row in rows)])


def _pipeline(root: Path, config: dict[str, Any]) -> Path:
    pipeline = root / "p.yaml"
    pipeline.write_text(yaml.safe_dump(config), encoding="utf-8")
    return pipeline


def envelope(summary: dict[str, object] | None = None, **rows: object) -> dict[str, Any]:
    """`summary` holds the counts of the top-level `tables`, `rows` those of the result."""
    listed = [{"name": t, "rows": (summary or {}).get(t, 2)} for t in FILES]
    tables = [{"name": t, "rows_out": rows.get(t, 2), "row_errors": 0} for t in FILES]
    return {"tables": listed, "result": {"tables": tables}}


def _found(checks: _outputs.Checks) -> dict[str, dict[str, int]]:
    return {name: check["found"] for name, check in checks.items() if check["found"]}


def judged(
    root: Path,
    *,
    output: dict[str, Any] | None = None,
    source: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, dict[str, int]]:
    """What each failing check found, after a mask run that wrote `output`."""
    root.mkdir(exist_ok=True)
    for table, rows in {**SOURCE, **(source or {})}.items():
        _write(root / "tier" / f"{table}.csv", rows)
    for table, rows in {**MASKED, **(output or {})}.items():
        _write(root / "run" / FILES[table], rows)
    pipeline = _pipeline(root, config or MASK)
    checks, _ = _outputs.check(pipeline, "mask", FILES, root / "tier", root / "run", envelope())
    return _found(checks)


def test_a_right_output_has_no_finding(tmp_path: Path) -> None:
    assert judged(tmp_path) == {}


@pytest.mark.parametrize(
    ("patients", "found"),
    [
        (
            people(("p-one", "Oak", "Lyn"), ("m-two", "Fir", "Ayer")),
            {"patients/Id/same-row": 1},
        ),
        (
            people(("P-ONE", "Oak", "Lyn"), ("m-two", "Fir", "Ayer")),
            {"patients/Id/same-row": 1},
        ),
        (
            people(("m-one", "ELM2", "Lyn"), ("m-two", "Fir", "Ayer")),
            {"patients/LAST/exact-cell": 1},
        ),
        (
            people(("m-one", "p-two", "Lyn"), ("m-two", "Fir", "Ayer")),
            {"patients/LAST/original": 1},
        ),
        (
            people(("m-one", "   ", "Lyn"), ("m-two", "Fir", "Ayer")),
            {"patients/LAST/erased": 1},
        ),
        (
            people(("m-one", "Oak", "Ash1"), ("m-two", "Fir", "Ayer")),
            {"patients/CITY/changed": 1},
        ),
    ],
    ids=["leaked", "other-case", "other-row", "other-column", "spaces", "kept-changed"],
)
def test_a_wrong_cell_is_found(
    tmp_path: Path, patients: list[dict[str, str]], found: dict[str, int]
) -> None:
    assert judged(tmp_path, output={"patients": patients})["i1"] == found


def test_a_kept_number_that_loses_its_zeros_is_found(tmp_path: Path) -> None:
    source = {"patients": people(("p-one", "Ash1", "02138"), ("p-two", "Elm2", "02139"))}
    output = {"patients": people(("m-one", "Oak", "2138"), ("m-two", "Fir", "02139"))}
    assert judged(tmp_path, source=source, output=output) == {"i1": {"patients/CITY/changed": 1}}


def test_a_key_of_another_parent_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-two", "m-two"))
    assert found == {"i2": {"visits/PATIENT/wrong-parent": 1}}


def test_a_source_orphan_that_comes_out_empty_has_no_parent_of_its_own(tmp_path: Path) -> None:
    found = judged(tmp_path, source=visits("p-one", "gone"), output=visits("m-one", ""))
    assert found["i2"]["visits/PATIENT/wrong-parent"] == 1


def test_a_relationship_that_read_no_key_is_not_a_pass(tmp_path: Path) -> None:
    empty = visits("", "")
    found = judged(tmp_path, source=empty, output=empty)
    assert found["i2"] == {"visits/PATIENT/read-nothing": 1}


def test_a_lost_row_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-one"))
    assert found["i4"] == {"visits/-/row-loss": 1}


def test_a_lost_parent_row_is_found_by_the_checks_that_own_it(tmp_path: Path) -> None:
    found = judged(tmp_path, output={"patients": people(("m-one", "Oak", "Lyn"))})
    assert found["i4"] == {"patients/-/row-loss": 1}
    assert found["i2"] == {"visits/PATIENT/orphan": 1}


def test_a_renamed_column_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-one", "m-two", column="PERSON"))
    assert found["i5"] == {"visits/-/file-names": 1, "visits/-/names": 1}


def test_a_parquet_field_of_another_type_is_found(tmp_path: Path) -> None:
    """The printed values are those of a text field, so only the file can show it."""
    numbers = {"visits": [{"PATIENT": "m-one", "NOTE": 1}, {"PATIENT": "m-two", "NOTE": 2}]}
    source = {"visits": [{"PATIENT": "p-one", "NOTE": 1}, {"PATIENT": "p-two", "NOTE": 2}]}
    found = judged(tmp_path, source=source, output=numbers)
    assert found["i5"] == {"visits/NOTE/file-type": 1}


def test_the_source_is_the_file_that_the_pipeline_declares(tmp_path: Path) -> None:
    declared = people(("m-one", "Ash1", "Lyn"), ("p-two", "Elm2", "Ayer"))
    _write(tmp_path / "tier" / "other.csv", declared)
    config = {**MASK, "sources": {**MASK["sources"], "patients": {"path": "./other.csv"}}}
    found = judged(tmp_path, config=config)
    assert found["i1"]["patients/Id/same-row"] == 1


def test_a_source_outside_the_tier_is_not_read(tmp_path: Path) -> None:
    _write(tmp_path / "outside.csv", SOURCE["patients"])
    config = {**MASK, "sources": {**MASK["sources"], "patients": {"path": "../outside.csv"}}}
    assert judged(tmp_path, config=config) == {"files": {"ValueError": 1}}


def test_a_column_that_the_tier_leaves_empty_is_named(tmp_path: Path) -> None:
    empty = {"patients": people(("p-one", "Ash1", ""), ("p-two", "Elm2", ""))}
    kept = {"patients": people(("m-one", "Oak", ""), ("m-two", "Fir", ""))}
    for table, rows in {**SOURCE, **empty}.items():
        _write(tmp_path / "tier" / f"{table}.csv", rows)
    for table, rows in {**MASKED, **kept}.items():
        _write(tmp_path / "run" / FILES[table], rows)
    checks, _ = _outputs.check(
        _pipeline(tmp_path, MASK), "mask", FILES, tmp_path / "tier", tmp_path / "run", envelope()
    )
    assert checks["i1"]["unread"] == ["patients/CITY"]


def test_a_file_that_is_not_there_is_not_a_pass(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, MASK)
    checks, counted = _outputs.check(pipeline, "mask", FILES, tmp_path, tmp_path, {})
    assert (_outputs.problems(checks), counted) == (["output-files"], {})


# --- where a source value may stand -------------------------------------------------------------

PEOPLE: dict[str, Any] = {
    "sources": {"patients": {"path": "./patients.csv"}},
    "tables": [
        {
            "name": "patients",
            "columns": [
                {"name": "FIRST", "strategy": "faker", "provider": "person_first_name"},
                {"name": "LAST", "strategy": "faker", "provider": "person_last_name"},
                {"name": "SSN", "strategy": "fpe"},
                {
                    "name": "BIRTHDATE",
                    "strategy": "date_shift",
                    "provider_config": {"min_days": 1, "max_days": 30},
                },
                {"name": "ADDRESS", "strategy": "passthrough"},
                {"name": "CITY", "strategy": "passthrough"},
                {"name": "BIRTHPLACE", "strategy": "passthrough"},
                {"name": "PROVIDER", "strategy": "passthrough"},
            ],
        }
    ],
}
COLUMNS = ("FIRST", "LAST", "SSN", "BIRTHDATE", "ADDRESS", "CITY", "BIRTHPLACE", "PROVIDER")
TOWN = "Ayer  Massachusetts  US"
_KEPT = [
    ("1 Quarry Lane", "Lynn", "Lynn  Massachusetts  US", "1b2c3d4e-0001"),
    ("2 Quarry Lane", "Ayer", TOWN, "1b2c3d4e-0002"),
]
BEFORE = [
    ("Ann1", "Ash1", "999-11-1111", "2000-01-01", *_KEPT[0]),
    ("Bea2", "Elm2", "999-22-2222", "2000-01-20", *_KEPT[1]),
]
AFTER = [
    ("Cy", "Oak", "888-33-3333", "2000-01-09", *_KEPT[0]),
    ("Di", "Fir", "888-44-4444", "2000-01-25", *_KEPT[1]),
]


def _people(root: Path, **first_row: str) -> dict[str, dict[str, int]]:
    for folder, rows in (("tier", BEFORE), ("run", AFTER)):
        table = [dict(zip(COLUMNS, row, strict=True)) for row in rows]
        if folder == "run":
            table[0] |= first_row
        _write(root / folder / "patients.csv", table)
    files = {"patients": "patients.csv"}
    pipeline = _pipeline(root, PEOPLE)
    checks, _ = _outputs.check(pipeline, "mask", files, root / "tier", root / "run", envelope())
    return _found(checks)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("SSN", "Elm2"),
        ("FIRST", "2 Quarry Lane"),
        ("LAST", "999-22-2222"),
        ("FIRST", TOWN),
        ("SSN", "1b2c3d4e-0002"),
    ],
    ids=[
        "surname-in-ssn",
        "kept-address-in-first",
        "ssn-in-last",
        "birthplace-in-first",
        "provider-in-ssn",
    ],
)
def test_a_value_in_a_column_that_may_not_hold_it_is_found(
    tmp_path: Path, column: str, value: str
) -> None:
    assert _people(tmp_path, **{column: value}) == {"i1": {f"patients/{column}/original": 1}}


@pytest.mark.parametrize(
    ("column", "value"),
    [("SSN", "999-22-2222"), ("BIRTHDATE", "2000-01-20"), ("FIRST", "Ayer")],
    ids=["fpe-of-its-kind", "date-of-its-kind", "a-name-that-is-a-town"],
)
def test_a_value_that_a_column_may_hold_is_not_found(
    tmp_path: Path, column: str, value: str
) -> None:
    assert _people(tmp_path, **{column: value}) == {}


def test_an_empty_text_where_the_source_is_empty_is_found_in_parquet(tmp_path: Path) -> None:
    source = {"visits": [{"PATIENT": "p-one", "NOTE": ""}, {"PATIENT": "p-two", "NOTE": "b"}]}
    kept = {"visits": [{"PATIENT": "m-one", "NOTE": None}, {"PATIENT": "m-two", "NOTE": "b"}]}
    changed = {"visits": [{"PATIENT": "m-one", "NOTE": ""}, {"PATIENT": "m-two", "NOTE": "b"}]}
    assert judged(tmp_path / "null", source=source, output=kept) == {}
    found = judged(tmp_path / "text", source=source, output=changed)
    assert found == {"i1": {"visits/NOTE/changed": 1}}


def _noted(
    root: Path,
    before: str,
    after: str,
    *,
    column: dict[str, Any] | None = None,
    source: str = "csv",
) -> dict[str, Any]:
    """The I1 cell check of a run whose second kept `NOTE` cell went from `before` to `after`."""
    rows = [{"PATIENT": "p-one", "NOTE": "a"}, {"PATIENT": "p-two", "NOTE": before}]
    columns = [VISIT_COLUMNS[0], column or VISIT_COLUMNS[1]]
    config = {**MASK, "tables": [MASK["tables"][0], {"name": "visits", "columns": columns}]}
    declared = {**MASK["sources"], "visits": {"path": f"./visits.{source}"}}
    for table, held in {**SOURCE, "visits": rows}.items():
        _write(root / "tier" / f"{table}.csv", held)
    _write(root / "tier" / f"visits.{source}", rows)
    out = [{"PATIENT": "m-one", "NOTE": "a"}, {"PATIENT": "m-two", "NOTE": after or None}]
    for table, held in {**MASKED, "visits": out}.items():
        _write(root / "run" / FILES[table], held)
    pipeline = _pipeline(root, {**config, "sources": declared})
    checks, _ = _outputs.check(pipeline, "mask", FILES, root / "tier", root / "run", envelope())
    return checks["i1"]


TYPED = {"name": "NOTE", "strategy": "passthrough", "logical_type": "string"}


@pytest.mark.parametrize("word", ["null", "NA", "#N/A N/A"])
def test_a_word_for_no_value_that_comes_out_empty_is_counted_not_failed(
    tmp_path: Path, word: str
) -> None:
    check = _noted(tmp_path, word, "")
    assert check["found"] == {}
    assert check["emptied_words"] == {"visits/NOTE": 1}
    assert _outputs.note({"i1": check}) == " (emptied_words visits/NOTE: 1)"


@pytest.mark.parametrize(
    ("before", "after", "extra"),
    [
        ("null", "null", {}),
        ("nil", "", {}),
        ("Lyn", "", {}),
        ("null", "nil", {}),
        ("null", "", {"column": TYPED}),
        ("null", "", {"source": "parquet"}),
    ],
    ids=["word-stays", "other-word", "real-value", "other-text", "typed", "parquet-source"],
)
def test_any_other_change_of_a_kept_cell_is_found(
    tmp_path: Path, before: str, after: str, extra: dict[str, Any]
) -> None:
    check = _noted(tmp_path, before, after, **extra)
    assert check["found"] == {"visits/NOTE/changed": 1}
    assert check["emptied_words"] == {}


def test_a_typed_column_that_keeps_its_word_is_clean(tmp_path: Path) -> None:
    assert _noted(tmp_path, "null", "null", column=TYPED)["found"] == {}


def test_a_kept_column_that_is_gone_is_a_change_also_where_it_was_empty() -> None:
    rules = {"note": i1_leaks.Rule("passthrough")}
    assert i1_leaks.changed_cells("t", rules, [{"note": None}], [{}]) == ["t/note/0"]


# --- the reported counts ----------------------------------------------------------------------


COUNTED = {"patients": 2, "visits": 2}


@pytest.mark.parametrize("rows", [0, 3, "2", None, True], ids=repr)
def test_a_row_count_that_is_not_the_file_s_is_found(rows: object) -> None:
    in_result = _outputs.reported_rows(envelope(visits=rows), COUNTED)
    assert in_result["found"] == {"visits/-/reported-rows": 1}
    in_summary = _outputs.reported_rows(envelope({"visits": rows}), COUNTED)
    assert in_summary["found"] == {"visits/-/reported-summary": 1}


def test_a_result_that_reports_no_count_is_not_a_pass() -> None:
    assert _outputs.reported_rows({}, {"patients": 2})["found"] == {"read-nothing": 1}
    assert _outputs.reported_rows(envelope(), {})["found"] == {"read-nothing": 1}


# --- the text a run left ----------------------------------------------------------------------

KEY = "c3" * 32
ADDRESS = "12 Quarry Lane"


def searched(
    root: Path, note: object, *, mode: str = "mask", at: tuple[str, ...] = ("payload", "note")
) -> dict[str, int]:
    """What the search finds when the evidence record holds `note` at `at`."""
    for table, rows in SOURCE.items():
        _write(root / "tier" / f"{table}.csv", rows)
    record: dict[str, Any] = {"kind": "evidence"}
    node = record
    for name in at[:-1]:
        node = node.setdefault(name, {})
    node[at[-1]] = note
    rows = [record, {"kind": "run-result"}]
    refusal = [RefusalSet.build([ADDRESS, "2138"])]
    check = _outputs.text_check(
        _pipeline(root, MASK),
        mode,
        root / "tier",
        rows,
        {"stdout": "", "stderr": "done"},
        refusal,
        KEY,
        1 << 20,
    )
    return check["found"]


@pytest.mark.parametrize(
    ("note", "found"),
    [
        ("all done", {}),
        (f"key {KEY}", {"evidence-manifests/key": 1}),
        (ADDRESS, {"evidence-manifests/source-value": 1}),
        (2138, {"evidence-manifests/source-value": 1}),
        ("row p-two", {"evidence-manifests/source-value": 1}),
    ],
    ids=["clean", "key", "kept-identifier", "bare-number", "replaced-value"],
)
def test_a_library_record_is_searched(tmp_path: Path, note: object, found: dict[str, int]) -> None:
    assert searched(tmp_path, note) == found


@pytest.mark.parametrize(
    "at",
    [("payload", "row_counts", "visits"), ("payload", "output_fingerprints", "v", "size_bytes")],
)
def test_a_number_at_a_count_field_is_a_count(tmp_path: Path, at: tuple[str, ...]) -> None:
    assert searched(tmp_path, 2138, at=at) == {}


def test_the_records_of_a_generated_run_are_searched(tmp_path: Path) -> None:
    assert searched(tmp_path, ADDRESS, mode="generate") == {"evidence-manifests/source-value": 1}


@pytest.mark.parametrize("kinds", [[], ["evidence"], ["run-result", "run-result"]])
def test_a_run_without_both_records_was_not_read(tmp_path: Path, kinds: list[str]) -> None:
    for table, rows in SOURCE.items():
        _write(tmp_path / "tier" / f"{table}.csv", rows)
    check = _outputs.text_check(
        _pipeline(tmp_path, MASK),
        "mask",
        tmp_path / "tier",
        [{"kind": kind} for kind in kinds],
        {"stdout": "done"},
        [],
        KEY,
        1 << 20,
    )
    assert check["found"] == {"read-nothing": 1}


# --- generated tables -------------------------------------------------------------------------

GENERATE: dict[str, Any] = {
    "tables": [
        {
            "name": "patients",
            "row_count": 2,
            "generate_columns": [{"name": "Id", "type": "faker", "unique": True}],
        },
        {
            "name": "visits",
            "row_count": 2,
            "generate_columns": [
                {
                    "name": "PATIENT",
                    "type": "reference",
                    "reference_table": "patients",
                    "reference_column": "Id",
                },
                {"name": "COST", "type": "distribution", "output_type": "decimal(2)"},
            ],
        },
    ]
}


def _generated(
    root: Path, parents: list[str], rows: list[tuple[str, object]]
) -> dict[str, dict[str, int]]:
    _write(root / "patients.csv", [{"Id": ident} for ident in parents])
    _write(root / "visits.parquet", [{"PATIENT": p, "COST": c} for p, c in rows])
    pipeline = _pipeline(root, GENERATE)
    checks, _ = _outputs.check(pipeline, "generate", FILES, root, root, {})
    return _found(checks)


def money(*amounts: str) -> list[object]:
    return [decimal.Decimal(amount) for amount in amounts]


ONE, TWO = money("1.50", "2.00")
PARENTS = ["m-one", "m-two"]


@pytest.mark.parametrize(
    ("parents", "rows", "expected"),
    [
        (PARENTS, [("m-one", ONE), ("m-two", TWO)], {}),
        (PARENTS, [("m-one", ONE), ("nobody", TWO)], {"i2": {"visits/PATIENT/orphan": 1}}),
        (PARENTS, [("m-one", ONE), ("", TWO)], {"i2": {"visits/PATIENT/empty": 1}}),
        (PARENTS, [("m-one", ONE)], {"i4": {"visits/-/generated-count": 1}}),
        (
            ["m-one", "m-one"],
            [("m-one", ONE), ("m-one", TWO)],
            {"i2": {"patients/Id/parent-key": 1}},
        ),
        (["m-one", ""], [("m-one", ONE), ("m-one", TWO)], {"i2": {"patients/Id/parent-key": 1}}),
        (PARENTS, [("m-one", "1.50"), ("m-two", "2.00")], {"i5": {"visits/COST/file-type": 1}}),
    ],
    ids=["right", "orphan", "empty-key", "lost-row", "twice", "no-id", "file-type"],
)
def test_generated_tables_are_judged_against_the_pipeline(
    tmp_path: Path,
    parents: list[str],
    rows: list[tuple[str, object]],
    expected: dict[str, Any],
) -> None:
    assert _generated(tmp_path, parents, rows) == expected


def test_a_blank_generated_key_is_missing(tmp_path: Path) -> None:
    found = _generated(tmp_path, ["   ", "m-two"], [("   ", ONE), ("m-two", TWO)])
    assert found == {"i2": {"patients/Id/parent-key": 1, "visits/PATIENT/empty": 1}}


# --- in the harness ---------------------------------------------------------------------------


def test_the_record_says_what_each_check_read(node: Path) -> None:
    assert start(node, {}, {"mode": "generate"}) == 0
    mask, generate = results(node)["jobs"]
    both_passes = {"i1-text", "i1-text-burst", "i4-reported", "i4-reported-burst"}
    assert set(mask["output_checks"]) == {"i1", "i4", "i5"} | both_passes
    assert set(generate["output_checks"]) == {"i4", "i5"} | both_passes
    assert all(check["read"] for check in mask["output_checks"].values())


@pytest.mark.parametrize(
    ("plan", "checks"),
    [
        ({"echo": True}, {"output-i1"}),
        ({"records_say_source": True}, {"output-i1-text", "output-i1-text-burst"}),
        ({"records_say_source": "burst"}, {"output-i1-text-burst"}),
        ({"records_say_key": True}, {"output-i1-text", "output-i1-text-burst"}),
        ({"rows_out": 0}, {"output-i4-reported"}),
        ({"burst_rows_out": 0}, {"output-i4-reported-burst"}),
        ({"summary_rows": 0}, {"output-i4-reported", "output-i4-reported-burst"}),
    ],
    ids=["cells", "records", "burst-record", "key", "rows", "burst-rows", "summary-rows"],
)
def test_a_job_whose_output_is_wrong_fails(
    node: Path, plan: dict[str, Any], checks: set[str]
) -> None:
    assert start(node, {"plan": plan}) == 1
    assert set(failed(node)) == checks
    assert SOURCE_VALUE not in json.dumps(results(node))


@pytest.mark.parametrize("mode", ["mask", "generate"])
def test_each_job_of_a_project_answers_for_its_own_records(node: Path, mode: str) -> None:
    shared = {"project": "shared", "pipeline": "p.yaml", "mode": mode}
    plan = {"records_say_source": "job-2"}  # one pipeline for both, so the plan names the job
    assert start(node, {**shared, "plan": plan}, {**shared, "plan": plan}) == 1
    said = {"output-i1-text", "output-i1-text-burst"}
    assert failed_jobs(node) == {"job-1": set(), "job-2": said}


def test_the_pair_that_is_verified_is_the_one_searched(tmp_path: Path) -> None:
    assert _isolation.RECORD_KINDS == tuple(_outputs.RECORD_SURFACES)
    library = tmp_path / ".decoy/library/objects"
    library.mkdir(parents=True)
    for number, run in enumerate(["one", "two", "one"]):
        (library / f"{number}.json").write_text(json.dumps({"invocation_id": run, "n": number}))
    stored = _isolation.stored_objects(tmp_path)
    assert stored is not None
    assert [row["n"] for row in _isolation.by_invocation(stored)["one"]] == [0, 2]
