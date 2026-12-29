"""A word such as `NA` in a column with a declared type is the text it is; an empty field is empty."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app

INTEGER = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
WORDS = ["NA", '"NA"', "N/A", "n/a", "null", "NULL", "None", "nan"]


def _run(folder: Path, cell: str, column: dict[str, Any]) -> tuple[int, str, list[str]]:
    """The exit code, the output and the cells of `v` that a run leaves."""
    (folder / "in.csv").write_text(f"id,v\n1,40\n2,{cell}\n", "utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "csv", "path": "in.csv", "has_header": True}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "v", "strategy": "passthrough", **column},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), "utf-8")
    result = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    written = list(folder.rglob("t.csv"))
    if not written:
        return result.exit_code, result.output, []
    with written[0].open(encoding="utf-8", newline="") as handle:
        return result.exit_code, result.output, [row["v"] for row in csv.DictReader(handle)]


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("word", WORDS)
def test_a_word_in_a_number_column_stops_the_run(word: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, word, INTEGER)
    assert code != 0 and cells == []
    assert "declared_integer_invalid" in said


@pytest.mark.parametrize("word", WORDS)
def test_a_word_in_a_text_column_stays(word: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, word, TEXT)
    assert code == 0, said
    assert cells == ["40", word.strip('"')]


@pytest.mark.parametrize("cell", ["", '""'])
@pytest.mark.parametrize("policy", ["fail", "null"])
def test_an_empty_field_is_empty(cell: str, policy: str, tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, cell, {**INTEGER, "error_policy": policy})
    assert code == 0, said
    assert cells == ["40", ""]


def test_a_listed_word_is_empty(tmp_path: Path) -> None:
    listed = {**INTEGER, "sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}}
    code, said, cells = _run(tmp_path, "NA", listed)
    assert code == 0, said
    assert cells == ["40", ""]


def test_a_word_that_is_not_listed_stops_the_run(tmp_path: Path) -> None:
    listed = {**INTEGER, "sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}}
    code, _said, cells = _run(tmp_path, "n/a", listed)
    assert code != 0 and cells == []


def test_a_word_in_a_column_with_no_type_is_empty(tmp_path: Path) -> None:
    code, said, cells = _run(tmp_path, "NA", {})
    assert code == 0, said
    assert cells == ["40", ""]


_TEXT_WITH_WORDS = {"name": "v", "strategy": "passthrough", **TEXT}


def _keyed_config(folder: Path, column: dict[str, Any] = _TEXT_WITH_WORDS) -> Path:
    """A pipeline with a reversible `fpe` column and a declared text column that holds words."""
    (folder / "in.csv").write_text("id,ssn,v\n1,123456789,NA\n2,987654321,null\n3,111223333,\n")
    secret = folder / "mask.secret"
    secret.write_text("a" * 64, "utf-8")
    secret.chmod(0o600)
    ssn = {"name": "ssn", "strategy": "fpe", "namespace": "n", "provider_config": {}}
    ssn["provider_config"] = {"charset": "digits"}
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"file:{secret}"},
        "sources": {"t": {"type": "file", "format": "csv", "path": "in.csv", "has_header": True}},
        "tables": [
            {"name": "t", "columns": [{"name": "id", "strategy": "passthrough"}, ssn, column]}
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(folder / "t.csv")}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), "utf-8")
    return folder / "p.yaml"


def _cells(path: Path, name: str = "v") -> list[str]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [row[name] for row in csv.DictReader(handle)]


@pytest.mark.parametrize("options", [["--no-native"], []])
def test_every_run_route_keeps_the_word(options: list[str], tmp_path: Path) -> None:
    _keyed_config(tmp_path)
    result = CliRunner().invoke(app, ["run", "p.yaml", *options])
    assert result.exit_code == 0, result.output
    assert _cells(tmp_path / "t.csv") == ["NA", "null", ""]


def test_mask_keeps_the_word(tmp_path: Path) -> None:
    _keyed_config(tmp_path)
    frame = decoy.mask(None, "p.yaml", native=False)
    assert frame["v"].tolist()[:2] == ["NA", "null"]


def test_unmask_keeps_the_word(tmp_path: Path) -> None:
    _keyed_config(tmp_path)
    run = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    assert run.exit_code == 0, run.output
    result = CliRunner().invoke(app, ["unmask", "p.yaml", "t.csv", "-o", "back.csv"])
    assert result.exit_code == 0, result.output
    assert _cells(tmp_path / "back.csv") == ["NA", "null", ""]
    assert _cells(tmp_path / "back.csv", "ssn")[0] == "123456789"


def test_tokenize_and_detokenize_keep_the_word(tmp_path: Path) -> None:
    config = _keyed_config(tmp_path)
    loaded = yaml.safe_load(config.read_text("utf-8"))
    loaded["tables"][0]["columns"][1] = {"name": "ssn", "strategy": "tokenize", "namespace": "n"}
    config.write_text(yaml.safe_dump(loaded), "utf-8")
    made = CliRunner().invoke(app, ["tokenize", "p.yaml", "--vault", "v.db"])
    assert made.exit_code == 0, made.output
    assert _cells(tmp_path / "t.csv") == ["NA", "null", ""]
    back = CliRunner().invoke(
        app, ["detokenize", "p.yaml", "t.csv", "--vault", "v.db", "-o", "b.csv"]
    )
    assert back.exit_code == 0, back.output
    assert _cells(tmp_path / "b.csv") == ["NA", "null", ""]


@pytest.mark.parametrize("strategy", ["passthrough", "redact"])
def test_report_integrity_reads_the_word_as_the_run_does(strategy: str, tmp_path: Path) -> None:
    _keyed_config(tmp_path, {"name": "v", "strategy": strategy, **TEXT})
    run = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    assert run.exit_code == 0, run.output
    result = CliRunner().invoke(
        app, ["report", "integrity", "t.csv", "--source", "in.csv", "--config", "p.yaml", "--json"]
    )
    assert result.exit_code == 0, result.output
    checked = json.loads(result.output)["report"]["policy_validation"]
    # `NA` and `null` are two values of the text column, in the source and in the output.
    (words,) = [row for row in checked if row["column"] == "v"]
    assert words["source_distinct"] == 2, words
    assert words["output_distinct"] == (2 if strategy == "passthrough" else 1), words


def test_report_fidelity_counts_the_words_of_a_text_column(tmp_path: Path) -> None:
    _keyed_config(tmp_path)
    run = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    assert run.exit_code == 0, run.output
    args = ["report", "fidelity", "in.csv", "t.csv", "--config", "p.yaml"]
    result = CliRunner().invoke(app, [*args, "--json"])
    assert result.exit_code == 0, result.output
    marginal = json.loads(result.output)["marginal"]
    (words,) = [column for column in marginal["columns"] if column["column"] == "v"]
    assert words["method"] == "tvd" and words["similarity"] == 1.0, words


def test_report_integrity_still_compares_a_number_column_as_numbers(tmp_path: Path) -> None:
    """A run writes `007` of an integer column as `7`, which is the same value."""
    _keyed_config(tmp_path, {"name": "v", "strategy": "passthrough", **INTEGER})
    (tmp_path / "in.csv").write_text("id,ssn,v\n1,123456789,007\n2,987654321,8\n3,111223333,9\n")
    run = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    assert run.exit_code == 0, run.output
    assert _cells(tmp_path / "t.csv") == ["7", "8", "9"]
    args = ["report", "integrity", "t.csv", "--source", "in.csv", "--config", "p.yaml", "--json"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    checked = json.loads(result.output)["report"]["policy_validation"]
    (numbers,) = [row for row in checked if row["column"] == "v"]
    assert numbers["bytes_identical"] is True, numbers


def test_report_integrity_counts_a_word_as_a_value_for_the_detectors(tmp_path: Path) -> None:
    """The share of cells that match a detector counts the word, in the output as in the source."""
    kept = {"name": "v", "strategy": "truncate", "provider_config": {"length": 11}, **TEXT}
    _keyed_config(tmp_path, kept)
    (tmp_path / "in.csv").write_text(
        "id,ssn,v\n1,123456789,123-45-6789\n2,987654321,321-54-9876\n3,111223333,NA\n"
    )
    run = CliRunner().invoke(app, ["run", "p.yaml", "--no-native"])
    assert run.exit_code == 0, run.output
    args = ["report", "integrity", "t.csv", "--source", "in.csv", "--config", "p.yaml", "--json"]
    result = CliRunner().invoke(app, args)
    found = json.loads(result.output)["report"]["residual_pii"]
    (column,) = [row for row in found if (row["column"], row["detector_id"]) == ("v", "ssn")]
    assert round(column["match_rate"], 2) == 0.67, column


def _integrity(folder: Path, output: str, column: dict[str, Any], source: str) -> dict[str, Any]:
    """The policy finding of `report integrity` on `v` for these two files."""
    _keyed_config(folder, {"name": "v", "strategy": "passthrough", **column})
    (folder / "in.csv").write_text(f"id,ssn,v\n{source}")
    (folder / "out.csv").write_text(f"id,ssn,v\n{output}")
    args = ["report", "integrity", "out.csv", "--source", "in.csv", "--config", "p.yaml", "--json"]
    result = CliRunner().invoke(app, args)
    checked = json.loads(result.stdout)["report"]["policy_validation"]
    (found,) = [row for row in checked if row["column"] == "v"]
    return found


DATE = {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}}


@pytest.mark.parametrize(("column", "cell"), [(INTEGER, "40"), (DATE, "2024-01-05")])
def test_a_word_in_the_output_is_not_an_empty_cell(
    column: dict[str, Any], cell: str, tmp_path: Path
) -> None:
    source = f"1,x,{cell}\n2,y,\n"
    same = _integrity(tmp_path, source, column, source)
    assert same["bytes_identical"] is True, same
    found = _integrity(tmp_path, f"1,x,{cell}\n2,y,NA\n", column, source)
    assert found["bytes_identical"] is False, found


def test_an_empty_cell_beside_a_leading_zero_is_still_the_same_number(tmp_path: Path) -> None:
    found = _integrity(tmp_path, "1,x,7\n2,y,\n", INTEGER, "1,x,007\n2,y,\n")
    assert found["bytes_identical"] is True, found


def test_the_chosen_table_is_read_by_its_columns_without_a_local_source(tmp_path: Path) -> None:
    config = _keyed_config(tmp_path)
    loaded = yaml.safe_load(config.read_text("utf-8"))
    loaded["sources"]["t"] = {"type": "s3", "format": "csv", "bucket": "b", "key": "in.csv"}
    config.write_text(yaml.safe_dump(loaded), "utf-8")
    for name in ("before.csv", "after.csv"):
        (tmp_path / name).write_text("id,ssn,v\n1,x,NA\n2,y,null\n3,z,\n")
    args = ["after.csv", "--config", "p.yaml", "--json"]
    integrity = CliRunner().invoke(app, ["report", "integrity", "--source", "before.csv", *args])
    # 4: the made-up files keep their `ssn` cells, which the report finds.
    assert integrity.exit_code == 4, integrity.output
    checked = json.loads(integrity.stdout)["report"]["policy_validation"]
    (words,) = [row for row in checked if row["column"] == "v"]
    assert (words["source_distinct"], words["output_distinct"]) == (2, 2), words
    fidelity = CliRunner().invoke(app, ["report", "fidelity", "before.csv", *args])
    marginal = json.loads(fidelity.stdout)["marginal"]
    (column,) = [c for c in marginal["columns"] if c["column"] == "v"]
    assert column["method"] == "tvd" and column["similarity"] == 1.0, column


def test_report_diff_counts_a_word_of_a_written_file_as_a_value(tmp_path: Path) -> None:
    """A run writes only an empty field for an empty cell, so `NA` in its output is a value."""
    for run, word in (("a", "NA"), ("b", "")):
        folder = tmp_path / run
        folder.mkdir()
        config = _keyed_config(folder)
        (folder / "in.csv").write_text(f"id,ssn,v\n1,123456789,{word}\n2,987654321,x\n")
        args = ["run", str(config), "--no-native", "--evidence-out", str(folder / "e.json")]
        done = CliRunner().invoke(app, args)
        assert done.exit_code == 0, done.output
    result = CliRunner().invoke(app, ["report", "diff", "a/e.json", "b/e.json", "--json"])
    (table,) = json.loads(result.stdout)["table_deltas"]
    (column,) = [delta for delta in table["column_deltas"] if delta["column"] == "v"]
    assert column["null_count_delta"] == 1 and column["unique_count_delta"] == -1, column


@pytest.mark.parametrize(
    "arguments",
    ['sentinel_to_null: {id: "sentinel/exact/v1", values: ["NA"]}', 'error_policy: "null"'],
)
def test_the_language_takes_the_options_for_a_word(arguments: str, tmp_path: Path) -> None:
    """The guides say so: a `.decoy` file can ask for an empty cell."""
    (tmp_path / "in.csv").write_text("id,v\n1,40\n2,NA\n")
    (tmp_path / "p.decoy").write_text(
        'decoy 1\n\npipeline {\n  mask t from csv("in.csv", header: true) to csv("t.csv") {\n'
        f"    v as integer : passthrough({arguments})\n    keep id\n  }}\n}}\n"
    )
    result = CliRunner().invoke(app, ["run", "p.decoy"])
    assert result.exit_code == 0, result.output
    assert _cells(next(tmp_path.rglob("t.csv"))) == ["40", ""]


def test_a_frame_read_keeps_the_word_as_the_joins_guide_says(tmp_path: Path) -> None:
    import pandas as pd

    (tmp_path / "in.csv").write_text("v\nNA\n\n")
    frame = pd.read_csv("in.csv", dtype=str, keep_default_na=False, na_values=[""])
    assert frame["v"].tolist()[0] == "NA"
    assert pd.read_csv("in.csv", dtype=str)["v"].isna().all()


def test_a_text_column_is_compared_as_text(tmp_path: Path) -> None:
    """A `string` column has no number reading: `007` and `7` are two values."""
    found = _integrity(tmp_path, "1,x,7\n2,y,8\n", TEXT, "1,x,007\n2,y,8\n")
    assert found["bytes_identical"] is False, found


@pytest.mark.parametrize("written", [9007199254740992, 9007199254740993])
def test_two_large_ids_beside_an_empty_cell_stay_two_numbers(written: int, tmp_path: Path) -> None:
    """A float holds no whole number past 2**53 exactly; 9007199254740993 is not ...992."""
    source = "1,x,9007199254740992\n2,y,\n"
    found = _integrity(tmp_path, f"1,x,{written}\n2,y,\n", INTEGER, source)
    unchanged = written == 9007199254740992
    assert found["bytes_identical"] is unchanged, found
    args = ["report", "fidelity", "in.csv", "out.csv", "--config", "p.yaml", "--json"]
    result = CliRunner().invoke(app, args)
    marginal = json.loads(result.stdout)["marginal"]
    (column,) = [c for c in marginal["columns"] if c["column"] == "v"]
    assert (column["similarity"] == 1.0) is unchanged, column
