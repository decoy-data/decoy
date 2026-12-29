"""The block "Shaping the table first" of the language guide runs on a CSV file as it is written."""

from __future__ import annotations

import csv
import json
import uuid
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from decoy_engine.plan import PlanCompileError
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.gate import run_config_only_checks
from decoy.lang import compile_text
from tests.engine_capability import checks_source_types, reads_declared_types

_PAGE = Path(__file__).resolve().parents[2] / "docs/guides/decoy-language/02-masking.md"
_HEADER = "id,email,first_name,last_name,status,age,signup_date,internal_notes"
_ROWS = [
    "1,ann@example.invalid,Ann,Lee,ACTIVE,30,2024-01-05,n1",
    "2,bob@example.invalid,Bob,Ray,TEST,40,2024-01-06,n2",  # status
    "3,cy@example.invalid,Cy,Fox,ACTIVE,9,2024-01-07,n3",  # 9 is less than 18, and "9" is not
    "4,dee@example.invalid,Dee,Poe,ACTIVE,100,2024-02-01,n4",  # the reverse
    "5,ann@example.invalid,Ann,Lee,ACTIVE,31,2024-01-01,n5",  # an email that a later row has
    "6,eve@example.invalid,Eve,Orr,ACTIVE,018,2024-02-01,n6",
]


def _block() -> str:
    section = _PAGE.read_text("utf-8").split("## Shaping the table first", 1)[1]
    return section.split("```decoy\n", 1)[1].split("```", 1)[0]


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    (tmp_path / "signups.csv").write_text("\n".join([_HEADER, *_ROWS]) + "\n", "utf-8")
    return tmp_path


def _decoy(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, list(args))
    return result.exit_code, " ".join(result.output.split())


def _output(folder: Path) -> list[dict[str, str]]:
    [path] = (p for p in folder.rglob("signups.csv") if p.parent != folder)
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@reads_declared_types
def test_the_block_validates_and_runs(folder: Path) -> None:
    (folder / "p.decoy").write_text(_block(), "utf-8")
    code, said = _decoy("validate", "p.decoy")
    assert code == 0, said
    code, said = _decoy("run", "p.decoy", "--mask-secret", "env:DECOY_MASK_SECRET")
    assert code == 0, said

    rows = _output(folder)
    assert [r["id"] for r in rows] == ["4", "6", "1"]  # newest first, then by id
    assert [r["age"] for r in rows] == ["100", "18", "30"]
    assert "internal_notes" not in rows[0]
    source = "\n".join(_ROWS)
    assert all(r["full_name"] and r["full_name"] not in source for r in rows)
    assert all(r["email"] not in source and r["first_name"] == "REDACTED" for r in rows)


@reads_declared_types
@pytest.mark.parametrize("cell", ["", '""', "NA", "n/a", "null", "NULL"])
def test_an_empty_cell_is_no_number_and_stops_nothing(cell: str, folder: Path) -> None:
    """The guide says so: `age >= 18` does not hold for it."""
    with (folder / "signups.csv").open("a", encoding="utf-8") as handle:
        handle.write(f"7,gus@example.invalid,Gus,Kay,ACTIVE,{cell},2024-03-01,n7\n")
    (folder / "p.decoy").write_text(_block(), "utf-8")
    code, said = _decoy("run", "p.decoy", "--mask-secret", "env:DECOY_MASK_SECRET")
    assert code == 0, said
    assert [r["id"] for r in _output(folder)] == ["4", "6", "1"]


@reads_declared_types
def test_a_cell_with_other_text_stops_the_run(folder: Path) -> None:
    with (folder / "signups.csv").open("a", encoding="utf-8") as handle:
        handle.write("7,gus@example.invalid,Gus,Kay,ACTIVE,planted,2024-03-01,n7\n")
    (folder / "p.decoy").write_text(_block(), "utf-8")
    code, said = _decoy("run", "p.decoy", "--mask-secret", "env:DECOY_MASK_SECRET")
    assert code != 0
    assert "gus@" not in said and "planted" not in said
    assert [p for p in folder.rglob("signups.csv") if p.parent != folder] == []


@reads_declared_types
def test_the_block_without_the_type_is_refused_with_the_column(folder: Path) -> None:
    text = _block().replace("age as integer : passthrough", "keep age")
    assert "keep age" in text
    (folder / "p.decoy").write_text(text, "utf-8")
    assert "expression_literal_type_mismatch" in _decoy("validate", "p.decoy", "--json")[1]
    code, said = _decoy("validate", "p.decoy")
    assert code != 0
    assert "column 'age'" in said
    assert ">= 18" not in said


@reads_declared_types
def test_the_column_is_named_when_the_table_name_cannot_be(folder: Path) -> None:
    text = _block().replace("age as integer : passthrough", "keep age")
    text = text.replace("mask signups from", "mask 'customer records' from")
    assert "customer records" in text
    (folder / "p.decoy").write_text(text, "utf-8")
    code, said = _decoy("validate", "p.decoy")
    assert code != 0
    assert "It compares column 'age'." in said and "customer records" not in said


@checks_source_types
def test_validate_judges_a_parquet_column_by_its_type(folder: Path) -> None:
    pq.write_table(pa.table({"n": [1, 2], "s": ["a", "b"]}), folder / "in.parquet")
    program = """decoy 1

pipeline {{
  mask t from parquet("in.parquet") to parquet("out.parquet") {{
    s : redact when {condition}
    keep n
  }}
}}
"""
    (folder / "ok.decoy").write_text(program.format(condition="n == 1"), "utf-8")
    (folder / "bad.decoy").write_text(program.format(condition="n == '1'"), "utf-8")
    assert _decoy("validate", "ok.decoy")[0] == 0
    config = compile_text(program.format(condition="n == '1'")).config
    with pytest.raises(PlanCompileError) as caught:  # the config checks alone, not the compile
        run_config_only_checks(config, base_dir=folder)
    assert caught.value.code == "when_literal_type_mismatch"
    code, said = _decoy("validate", "bad.decoy", "--json")
    assert code != 0
    found = json.loads(CliRunner().invoke(app, ["validate", "bad.decoy", "--json"]).stdout)
    assert "when_literal_type_mismatch" in json.dumps(found)
    assert "column 'n'" in said and "column 's'" in said
