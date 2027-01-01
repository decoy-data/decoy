"""A `derived_aggregate` that cannot be calculated is refused, with an example that works.

Each test takes the example out of the shown text, puts it into the config and runs it, so a
hint that does not work when followed as written fails here.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()
INTEGER = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}


def _said(*argv: str) -> tuple[int, str]:
    result = runner.invoke(app, list(argv))
    return result.exit_code, " ".join(result.output.split())


def _examples(text: str) -> list[str]:
    """The backticked pieces of a shown text, as a person would copy them."""
    return re.findall(r"`([^`]+)`", text)


def _write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def _totals(folder: Path) -> set[str]:
    with next(folder.rglob("out.csv")).open(encoding="utf-8", newline="") as handle:
        return {row["total"] for row in csv.DictReader(handle)}


def _masked_yaml(folder: Path, values: list[str], op: str, declared: dict) -> Path:
    source = _write(folder, "t.csv", "v,total\n" + "".join(f"{value},0\n" for value in values))
    columns = [
        {"name": "v", "strategy": "passthrough", **declared},
        {
            "name": "total",
            "strategy": "derived_aggregate",
            "provider_config": {"op": op, "column": "v"},
        },
    ]
    config = {
        "version": 2,
        "global_settings": {"seed": 11},
        "sources": {"t": csv_source(source)},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(folder / "out.csv")}},
    }
    return _write(folder, "p.yaml", yaml.safe_dump(config, sort_keys=False))


def _masked_decoy(folder: Path, values: list[str], shape: str) -> Path:
    _write(folder, "t.csv", "v,total\n" + "".join(f"{value},0\n" for value in values))
    return _write(
        folder,
        "p.decoy",
        "decoy 1\n\npipeline {\n  seed 11\n"
        '  mask t from csv("t.csv", header: true) to csv("out.csv") {\n'
        f"    v {shape} : passthrough\n"
        "    total : derived_aggregate(op: sum, column: v)\n"
        "  }\n}\n",
    )


def _generated_yaml(folder: Path, label: dict) -> Path:
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "tables": [
            {
                "name": "orders",
                "row_count": 3,
                "generate_columns": [
                    {"name": "label", **label},
                    {"name": "total", "type": "derived_aggregate", "op": "sum", "column": "label"},
                ],
            }
        ],
        "targets": {"orders": {"type": "file", "format": "csv", "path": str(folder / "out.csv")}},
    }
    return _write(folder, "p.yaml", yaml.safe_dump(config, sort_keys=False))


def _generated_decoy(folder: Path, label: str) -> Path:
    return _write(
        folder,
        "p.decoy",
        "decoy 1\n\npipeline {\n  seed 3\n"
        '  generate orders rows 3 to csv("out.csv") {\n'
        f"    label = {label}\n"
        "    total = derived_aggregate(op: sum, column: label)\n"
        "  }\n}\n",
    )


def _run_ok(path: Path) -> None:
    code, text = _said("run", str(path), "--no-native")
    assert code == 0, text


def _refused(path: Path, *command: str) -> list[str]:
    code, text = _said(*command, str(path))
    assert code == 1, text
    assert "rerun with --verbose" not in text
    return _examples(text)


@pytest.mark.parametrize("command", [["validate"], ["run"]], ids=["validate", "run"])
def test_the_examples_for_a_masked_column_work(tmp_path: Path, command: list[str]) -> None:
    shown = _refused(_masked_yaml(tmp_path, ["1", "2"], "sum", {}), *command)

    shapes = [piece for piece in shown if piece.startswith("as ")]
    keys = [piece for piece in shown if piece.startswith(("logical_type:", "parse_format:"))]
    assert len(shapes) == 2 and len(keys) == 2, shown
    for number, shape in enumerate(shapes):
        folder = tmp_path / f"decoy{number}"
        folder.mkdir()
        _run_ok(_masked_decoy(folder, ["1", "2"], shape))
        assert _totals(folder) == {"3"}
    declared: dict = {}
    for piece in keys:
        declared.update(yaml.safe_load(piece))
    folder = tmp_path / "yaml"
    folder.mkdir()
    _run_ok(_masked_yaml(folder, ["1", "2"], "sum", declared))
    assert _totals(folder) == {"3"}


def test_the_date_example_for_max_works(tmp_path: Path) -> None:
    dates = ["2024-01-05", "2024-02-01"]
    shown = _refused(_masked_yaml(tmp_path, dates, "max", {}), "validate")

    keys = [piece for piece in shown if piece.startswith(("logical_type:", "parse_format:"))]
    declared: dict = {}
    for piece in keys[2:]:
        declared.update(yaml.safe_load(piece))
    assert declared["logical_type"] == "date", shown
    folder = tmp_path / "fixed"
    folder.mkdir()
    _run_ok(_masked_yaml(folder, dates, "max", declared))
    assert _totals(folder) == {"2024-02-01"}


def test_the_examples_for_a_generated_column_work(tmp_path: Path) -> None:
    labels = {"type": "categorical", "categories": ["a", "b"]}
    shown = _refused(_generated_yaml(tmp_path, labels), "run")

    generator = next(piece for piece in shown if piece.startswith("sequence("))
    keys: dict = {}
    for piece in shown:
        if piece.startswith(("type:", "start:")):
            keys.update(yaml.safe_load(piece))
    cast = next(piece for piece in shown if piece.startswith("output_type:"))
    numbers = {"type": "categorical", "categories": ["5", "5"]}

    # The generator, in both forms: rows 1, 2, 3.
    for name, build in (
        ("decoy", lambda folder: _generated_decoy(folder, generator)),
        ("yaml", lambda folder: _generated_yaml(folder, keys)),
        ("cast", lambda folder: _generated_yaml(folder, {**numbers, **yaml.safe_load(cast)})),
        (
            "cast_decoy",
            lambda folder: _generated_decoy(folder, f'categorical(["5", "5"], {cast})'),
        ),
    ):
        folder = tmp_path / name
        folder.mkdir()
        _run_ok(build(folder))
        assert _totals(folder) == ({"15"} if name.startswith("cast") else {"6"}), name


def test_the_examples_for_a_sum_past_the_integer_range_work(tmp_path: Path) -> None:
    too_large = [str(2**62), str(2**62)]
    shown = _refused(_masked_yaml(tmp_path, too_large, "sum", INTEGER), "run")

    shape = next(piece for piece in shown if piece.startswith("as "))
    declared: dict = {}
    for piece in shown:
        if piece.startswith(("logical_type:", "parse_format:")):
            declared.update(yaml.safe_load(piece))
    for name, build in (
        ("decoy", lambda folder: _masked_decoy(folder, too_large, shape)),
        ("yaml", lambda folder: _masked_yaml(folder, too_large, "sum", declared)),
    ):
        folder = tmp_path / name
        folder.mkdir()
        _run_ok(build(folder))
        assert _totals(folder) == {str(2**63)}, name
