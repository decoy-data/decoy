"""The output checks of prod-sim: each one is given a planted defect, and a clean run passes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.qa.prodsim import _outputs
from tests.unit.qa.prodsim._stub import SOURCE_VALUE, failed, results, start

FILES = {"patients": "patients.csv", "visits": "visits.parquet"}
MASK: dict[str, Any] = {
    "tables": [
        {"name": "patients", "columns": [{"name": "Id", "strategy": "hash"}]},
        {
            "name": "visits",
            "columns": [
                {"name": "PATIENT", "strategy": "hash"},
                {"name": "NOTE", "strategy": "passthrough"},
            ],
        },
    ],
    "relationships": [
        {
            "parent": {"table": "patients", "columns": ["Id"]},
            "children": [{"table": "visits", "columns": ["PATIENT"]}],
            "orphan_policy": "fail",
        }
    ],
}
SOURCE = {"patients": [{"Id": "p-one"}, {"Id": "p-two"}]}
SOURCE["visits"] = [{"PATIENT": "p-one", "NOTE": "a"}, {"PATIENT": "p-two", "NOTE": "b"}]
MASKED = {"patients": [{"Id": "m-one"}, {"Id": "m-two"}]}
MASKED["visits"] = [{"PATIENT": "m-one", "NOTE": "a"}, {"PATIENT": "m-two", "NOTE": "b"}]
EMPTY_KEYS = {
    "patients": [{"Id": "", "X": "a"}, {"Id": "", "X": "b"}],
    "visits": [{"PATIENT": "", "NOTE": "a"}, {"PATIENT": "", "NOTE": "b"}],
}
TEXTS = {surface: "done" for surface in _outputs.RECORD_SURFACES.values()}


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path.parent.mkdir(exist_ok=True)
    if path.suffix == ".parquet":
        pq.write_table(pa.Table.from_pylist(rows), path)
        return
    lines = [",".join(rows[0]), *(",".join(str(v) for v in row.values()) for row in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def judged(
    root: Path,
    *,
    output: dict[str, Any] | None = None,
    source: dict[str, Any] | None = None,
    texts: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    reported: int = 2,
) -> dict[str, dict[str, int]]:
    """What each failing check found, after a mask run that wrote `output`."""
    for table, rows in (source or SOURCE).items():
        _write(root / "tier" / f"{table}.csv", rows)
    for table, rows in {**MASKED, **(output or {})}.items():
        _write(root / "run" / FILES[table], rows)
    pipeline = root / "p.yaml"
    pipeline.write_text(yaml.safe_dump(config or MASK), encoding="utf-8")
    tables = [{"name": t, "rows_out": reported, "row_errors": 0} for t in FILES]
    checks = _outputs.check(
        pipeline,
        "mask",
        FILES,
        root / "tier",
        root / "run",
        {"result": {"tables": tables}},
        TEXTS if texts is None else texts,
    )
    return {name: check["found"] for name, check in checks.items() if check["found"]}


def visits(*patients: str, column: str = "PATIENT") -> dict[str, Any]:
    return {"visits": [{column: p, "NOTE": n} for p, n in zip(patients, "abc", strict=False)]}


def test_a_right_output_has_no_finding(tmp_path: Path) -> None:
    assert judged(tmp_path) == {}


def test_a_leaked_cell_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output={"patients": [{"Id": "p-one"}, {"Id": "m-two"}]})
    assert found["i1"] == {"patients/Id/same-row": 1}


def test_a_value_in_the_text_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, texts={**TEXTS, "stderr": "row p-two failed"})
    assert found == {"i1-text": {"stderr/source-value": 1}}


def test_a_key_of_another_parent_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-two", "m-two"))
    assert found == {"i2": {"visits/PATIENT/wrong-parent": 1}}


def test_a_lost_row_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-one"), reported=2)
    assert found["i4"] == {"visits/-/reported-count": 1, "visits/-/row-loss": 1}


def test_a_lost_parent_row_is_found_by_the_checks_that_own_it(tmp_path: Path) -> None:
    found = judged(tmp_path, output={"patients": [{"Id": "m-one"}]})
    assert found["i4"] == {"patients/-/reported-count": 1, "patients/-/row-loss": 1}
    assert found["i2"] == {"visits/PATIENT/orphan": 1}


def test_a_renamed_column_is_found(tmp_path: Path) -> None:
    found = judged(tmp_path, output=visits("m-one", "m-two", column="PERSON"))
    assert found == {"files": {"KeyError": 1}} or found["i5"] == {"visits/-/names": 1}


@pytest.mark.parametrize(
    ("check", "change"),
    [
        ("i1-text", {"texts": {}}),
        ("i1", {"source": EMPTY_KEYS}),
    ],
)
def test_a_check_that_read_nothing_is_not_a_pass(
    tmp_path: Path, check: str, change: dict[str, Any]
) -> None:
    assert judged(tmp_path, **change)[check] == {"read-nothing": 1}


def test_a_file_that_is_not_there_is_not_a_pass(tmp_path: Path) -> None:
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text(yaml.safe_dump(MASK), encoding="utf-8")
    checks = _outputs.check(pipeline, "mask", FILES, tmp_path, tmp_path, {}, TEXTS)
    assert _outputs.problems(checks) == ["output-files"]


GENERATE: dict[str, Any] = {
    "tables": [
        {"name": "patients", "row_count": 2, "generate_columns": [{"name": "Id", "type": "faker"}]},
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
                {"name": "COST", "type": "distribution"},
            ],
        },
    ]
}


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([("m-one", "1.5"), ("m-two", "2")], {}),
        ([("m-one", "1.5"), ("nobody", "2")], {"i2": {"visits/PATIENT/orphan": 1}}),
        ([("m-one", "1.5"), ("", "2")], {"i2": {"visits/PATIENT/empty": 1}}),
        ([("m-one", "1.5")], {"i4": {"visits/-/generated-count": 1}}),
        ([("m-one", "x"), ("m-two", "y")], {"i5": {"visits/COST/type": 1}}),
    ],
    ids=["right", "orphan", "empty-key", "lost-row", "type"],
)
def test_generated_tables_are_judged_against_the_pipeline(
    tmp_path: Path, rows: list[tuple[str, str]], expected: dict[str, Any]
) -> None:
    _write(tmp_path / "patients.csv", MASKED["patients"])
    _write(tmp_path / "visits.parquet", [{"PATIENT": p, "COST": c} for p, c in rows])
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text(yaml.safe_dump(GENERATE), encoding="utf-8")
    checks = _outputs.check(pipeline, "generate", FILES, tmp_path, tmp_path, {}, {})
    assert {name: c["found"] for name, c in checks.items() if c["found"]} == expected


# --- in the harness ---------------------------------------------------------------------------


def test_the_record_says_what_each_check_read(node: Path) -> None:
    assert start(node, {}, {"mode": "generate"}) == 0
    mask, generate = results(node)["jobs"]
    assert set(mask["output_checks"]) == {"i1", "i1-text", "i4", "i5"}
    assert set(generate["output_checks"]) == {"i4", "i5"}
    assert all(check["read"] for check in mask["output_checks"].values())


@pytest.mark.parametrize(
    ("plan", "check"),
    [({"echo": True}, "output-i1"), ({"records_say_source": True}, "output-i1-text")],
)
def test_a_job_whose_output_is_wrong_fails(node: Path, plan: dict[str, Any], check: str) -> None:
    assert start(node, {"plan": plan}) == 1
    assert check in failed(node)
    assert SOURCE_VALUE not in json.dumps(results(node))
