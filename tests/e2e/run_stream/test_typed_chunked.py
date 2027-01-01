"""Columns declared as text, whole number or date run with `--chunked` as they do without it."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()
ROWS = "id,code,qty,born\n1,NA,7,2020-01-02\n2,ab,,2021-03-04\n3,cd,9,\n"
CHUNKED = ["--chunked", "--chunk-size", "2"]


def _declared(name: str, kind: str, format_id: str, **more: object) -> dict:
    return {
        "name": name,
        "strategy": "passthrough",
        "logical_type": kind,
        "parse_format": {"id": format_id, **more},
    }


TYPED = [
    {"name": "id", "strategy": "passthrough"},
    _declared("code", "string", "string/exact/v1"),
    _declared("qty", "integer", "integer/ascii/v1", signed=True, bit_width=64),
    _declared("born", "date", "date/iso8601/v1"),
]


def _pipeline(folder: Path, columns: list, fmt: str = "csv", rows: str = ROWS) -> Path:
    (folder / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    (folder / "in.csv").write_text(rows, encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"t": csv_source(folder / "in.csv")},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": fmt, "path": str(folder / f"out.{fmt}")}},
    }
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _run(pipeline: Path, *flags: str):
    return runner.invoke(app, ["run", str(pipeline), "--no-native", "--json", *flags])


def _values(path: Path) -> object:
    return pq.read_table(path).to_pylist() if path.suffix == ".parquet" else path.read_bytes()


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_typed_columns_give_the_same_values_and_counts_chunked(tmp_path: Path, fmt: str) -> None:
    written = {}
    for label, flags in (("plain", []), ("chunked", CHUNKED)):
        folder = tmp_path / label
        folder.mkdir()
        evidence, document = folder / "evidence.json", folder / "result.json"
        result = _run(
            _pipeline(folder, TYPED, fmt),
            "--evidence-out",
            str(evidence),
            "--result",
            str(document),
            *flags,
        )

        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert [t["rows"] for t in payload["tables"]] == [3]
        assert payload["result"]["route"]["sink"] == "used"
        assert [t["rows_out"] for t in json.loads(document.read_text())["tables"]] == [3]
        assert json.loads(evidence.read_text())["row_counts"] == {"t": 3}
        written[label] = _values(folder / f"out.{fmt}")

    assert written["chunked"] == written["plain"]


@pytest.mark.parametrize("flags", [[], CHUNKED], ids=["plain", "chunked"])
def test_a_bad_value_on_a_late_row_publishes_nothing(tmp_path: Path, flags: list[str]) -> None:
    pipeline = _pipeline(tmp_path, TYPED, rows=ROWS + "4,ef,zz,2020-01-01\n")

    result = _run(pipeline, *flags)

    assert result.exit_code == 3, result.output
    assert "declared_integer_invalid" in result.output
    assert not (tmp_path / "out.csv").exists()


DECIMAL = _declared("qty", "decimal", "decimal/plain/v1", precision=8, scale=2)
FORMATTED = {**TYPED[3], "output_format": {"id": "date/iso8601/v1"}}
STILL_REFUSED = {"decimal": DECIMAL, "output_format": FORMATTED}


@pytest.mark.parametrize("case", sorted(STILL_REFUSED))
def test_what_still_needs_the_whole_table_is_refused_chunked(tmp_path: Path, case: str) -> None:
    column = STILL_REFUSED[case]
    columns = [column if c["name"] == column["name"] else c for c in TYPED]
    pipeline = _pipeline(tmp_path, columns)

    refused = _run(pipeline, *CHUNKED)

    assert refused.exit_code == 1, refused.output
    assert "streaming_unavailable" in refused.output
    assert not (tmp_path / "out.csv").exists()
    assert _run(pipeline).exit_code == 0


def test_a_quarantine_policy_is_refused_chunked(tmp_path: Path) -> None:
    columns = [*TYPED[:2], {**TYPED[2], "error_policy": "quarantine"}, TYPED[3]]
    pipeline = _pipeline(tmp_path, columns)
    config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    config["protected_quarantine"] = {
        "schema_version": 1,
        "access_policy": "tenant-job-owner",
        "retention_seconds": 604800,
        "max_rows": 100,
        "max_bytes": 1048576,
        "required_protection": "encrypted",
    }
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    result = _run(pipeline, *CHUNKED)

    assert result.exit_code == 1, result.output
    assert "streaming_unavailable" in result.output


@pytest.mark.parametrize("argv", [["run", "--help"], ["explain", "chunked"]])
def test_the_help_says_which_typed_columns_stream(argv: list[str]) -> None:
    text = " ".join(runner.invoke(app, argv, env={"COLUMNS": "200"}).output.split())
    words = " ".join(text.replace("│", " ").split())

    assert "declared as string, integer or date" in words
    assert "decimal or currency" in words
