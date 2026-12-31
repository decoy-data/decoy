"""`decoy fit` on a file that is not a comma-separated CSV says what it reads."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _fit(name: str, *extra: str) -> Result:
    return CliRunner().invoke(app, ["fit", name, "--has-header", *extra])


def _codes(result: Result) -> list[str]:
    return [w["code"] for w in json.loads(result.stdout)["warnings"]]


@pytest.mark.parametrize(
    ("name", "separator", "held"),
    [("t.tsv", "\t", "a tab"), ("t.txt", ";", "';'"), ("t.psv", "|", "'|'")],
)
def test_one_column_that_holds_a_separator_is_a_warning(
    name: str, separator: str, held: str
) -> None:
    Path(name).write_text(f"qaname{separator}qacity\nx{separator}y\n", encoding="utf-8")
    result = _fit(name, "--json")
    assert result.exit_code == 0, result.output
    [warning] = json.loads(result.stdout)["warnings"]
    assert warning["code"] == "fit_header_separator"
    assert held in warning["message"] and "comma-separated" in warning["message"]
    assert "If you expected several columns" in warning["message"]
    assert "qaname" not in warning["message"]
    printed = _fit(name)
    assert printed.exit_code == 0 and "comma-separated" in " ".join(printed.stderr.split())


@pytest.mark.parametrize("text", ["a,b\n1,2\n", "note\nhello\n"], ids=["two", "one-plain"])
def test_a_comma_separated_file_gives_no_separator_warning(text: str) -> None:
    Path("t.csv").write_text(text, encoding="utf-8")
    result = _fit("t.csv", "--json")
    assert result.exit_code == 0, result.output
    assert "fit_header_separator" not in _codes(result)


@pytest.mark.parametrize("name", ["x.parquet", "x.pq", "renamed.csv"])
def test_a_parquet_file_is_called_a_parquet_file(name: str) -> None:
    pq.write_table(pa.table({"a": [1, 2]}), name)
    result = _fit(name, "--json")
    assert result.exit_code == 1, result.output
    said = json.loads(result.stdout)["error"]
    assert "Parquet" in said and "comma-separated CSV" in said and "decoy scan" in said
    assert "NUL" not in said


@pytest.mark.parametrize(
    "data", [b"PAR1_id,name\n1,a\x00b\n", b"PAR1\x00\x01 not parquet"], ids=["csv", "stub"]
)
def test_a_file_without_parquet_metadata_keeps_the_csv_error(data: bytes) -> None:
    Path("t.csv").write_bytes(data)
    result = _fit("t.csv", "--json")
    assert result.exit_code == 1, result.output
    assert "Parquet" not in json.loads(result.stdout)["error"]
