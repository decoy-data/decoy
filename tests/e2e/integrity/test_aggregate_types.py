"""A `derived_aggregate` that cannot be calculated is refused, with the next step for its column."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()
MASKED_REMEDY = "declare it `as integer` or `as decimal`"
GENERATED_REMEDY = "`output_type: int` or `decimal(n)`"
OVERFLOW_REMEDY = "Declare the source column as a decimal, or add up fewer rows."
INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
DECIMAL = {
    "logical_type": "decimal",
    "parse_format": {"id": "decimal/plain/v1", "precision": 38, "scale": 0},
}


def _write(folder: Path, config: dict) -> Path:
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _masked(folder: Path, values: list[str], **declared: object) -> Path:
    """A masked table with a `sum` of its column `v`."""
    source = folder / "t.csv"
    source.write_text("v,total\n" + "".join(f"{value},0\n" for value in values), encoding="utf-8")
    columns = [
        {"name": "v", "strategy": "passthrough", **declared},
        {
            "name": "total",
            "strategy": "derived_aggregate",
            "provider_config": {"op": "sum", "column": "v"},
        },
    ]
    return _write(
        folder,
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "sources": {"t": csv_source(source)},
            "tables": [{"name": "t", "columns": columns}],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(folder / "out.csv")}},
        },
    )


def _said(*argv: str) -> tuple[int, str]:
    result = runner.invoke(app, list(argv))
    return result.exit_code, " ".join(result.output.split())


@pytest.mark.parametrize("command", [["validate"], ["run", "--no-native"]], ids=["validate", "run"])
def test_a_masked_column_without_a_type_is_told_to_declare_one(
    tmp_path: Path, command: list[str]
) -> None:
    code, text = _said(*command, str(_masked(tmp_path, ["1", "2"])))

    assert code == 1, text
    assert "cannot calculate with" in text
    assert MASKED_REMEDY in text and GENERATED_REMEDY in text
    assert not (tmp_path / "out.csv").exists()


def test_the_masked_column_with_a_type_passes(tmp_path: Path) -> None:
    code, text = _said("run", str(_masked(tmp_path, ["1", "2"], **INTEGER)), "--no-native")

    assert code == 0, text


def test_a_generated_text_column_is_refused_by_the_run(tmp_path: Path) -> None:
    generated = [
        {"name": "label", "type": "categorical", "categories": ["a", "b"]},
        {"name": "total", "type": "derived_aggregate", "op": "sum", "column": "label"},
    ]
    path = _write(
        tmp_path,
        {
            "version": 2,
            "global_settings": {"seed": 3},
            "tables": [{"name": "orders", "row_count": 3, "generate_columns": generated}],
            "targets": {
                "orders": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
            },
        },
    )

    code, text = _said("run", str(path))

    assert code == 1, text
    assert GENERATED_REMEDY in text
    assert "rerun with --verbose" not in text
    assert not (tmp_path / "out.csv").exists()


def test_a_sum_past_the_integer_range_says_what_to_change(tmp_path: Path) -> None:
    too_large = [str(2**62), str(2**62)]

    code, text = _said("run", str(_masked(tmp_path, too_large, **INTEGER)), "--no-native")

    assert code == 1, text
    assert OVERFLOW_REMEDY in text
    assert "rerun with --verbose" not in text
    assert not (tmp_path / "out.csv").exists()


def test_the_same_values_as_decimals_are_summed(tmp_path: Path) -> None:
    too_large = [str(2**62), str(2**62)]

    code, text = _said("run", str(_masked(tmp_path, too_large, **DECIMAL)), "--no-native")

    assert code == 0, text
    assert str(2**63) in (tmp_path / "out.csv").read_text(encoding="utf-8")
