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


@pytest.mark.parametrize(("op", "found"), [("max", "2024-02-01"), ("min", "2024-01-05")])
def test_the_date_example_works(tmp_path: Path, op: str, found: str) -> None:
    dates = ["2024-01-05", "2024-02-01"]
    shown = _refused(_masked_yaml(tmp_path, dates, op, {}), "validate")

    keys = [piece for piece in shown if piece.startswith(("logical_type:", "parse_format:"))]
    declared: dict = {}
    for piece in keys[2:]:
        declared.update(yaml.safe_load(piece))
    assert declared["logical_type"] == "date", shown
    folder = tmp_path / "fixed"
    folder.mkdir()
    _run_ok(_masked_yaml(folder, dates, op, declared))
    assert _totals(folder) == {found}


def test_the_examples_for_a_generated_column_work(tmp_path: Path) -> None:
    labels = {"type": "categorical", "categories": ["a", "b"]}
    shown = _refused(_generated_yaml(tmp_path, labels), "run")

    generator = next(piece for piece in shown if piece.startswith("sequence("))
    keys: dict = {}
    for piece in shown:
        if piece.startswith(("type:", "start:")):
            keys.update(yaml.safe_load(piece))
    whole, fraction = (piece for piece in shown if piece.startswith("output_type:"))
    assert "as many places as your numbers have" in " ".join(
        _said("run", str(_generated_yaml(tmp_path, labels)))[1].split()
    )

    def text_of(value: str, cast: str) -> dict:
        return {"type": "categorical", "categories": [value, value], **yaml.safe_load(cast)}

    # The generator, in both forms (rows 1, 2, 3), and each cast over text holding numbers.
    for name, build, total in (
        ("decoy", lambda folder: _generated_decoy(folder, generator), 6),
        ("yaml", lambda folder: _generated_yaml(folder, keys), 6),
        ("int", lambda folder: _generated_yaml(folder, text_of("5", whole)), 15),
        ("places", lambda folder: _generated_yaml(folder, text_of("5", fraction)), 15),
        ("halves", lambda folder: _generated_yaml(folder, text_of("2.5", fraction)), 7.5),
        (
            "int_decoy",
            lambda folder: _generated_decoy(folder, f'categorical(["5", "5"], {whole})'),
            15,
        ),
        (
            "halves_decoy",
            lambda folder: _generated_decoy(folder, f'categorical(["2.5", "2.5"], {fraction})'),
            7.5,
        ),
    ):
        folder = tmp_path / name
        folder.mkdir()
        _run_ok(build(folder))
        assert {float(value) for value in _totals(folder)} == {total}, name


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


def _tables(folder: Path, generated_op: str, start: int, masked: bool) -> Path:
    """A generate table that aggregates its column `v`, ahead of a mask table that sums its own."""
    generated = {
        "name": "made",
        "row_count": 3,
        "generate_columns": [
            {"name": "v", "type": "sequence", "start": start},
            {"name": "seen", "type": "derived_aggregate", "op": generated_op, "column": "v"},
        ],
    }
    config = yaml.safe_load(_masked_yaml(folder, ["1", "2"], "sum", {}).read_text())
    if not masked:
        config.pop("sources")
        config["tables"], config["targets"] = [], {}
    config["tables"].insert(0, generated)
    config["targets"]["made"] = {
        "type": "file",
        "format": "csv",
        "path": str(folder / "made.csv"),
    }
    return _write(folder, "p.yaml", yaml.safe_dump(config, sort_keys=False))


@pytest.mark.parametrize("command", [["validate"], ["run"]], ids=["validate", "run"])
def test_a_generated_count_ahead_does_not_change_the_masked_advice(
    tmp_path: Path, command: list[str]
) -> None:
    shown = _refused(_tables(tmp_path, "count", 1, masked=True), *command)

    assert any(piece.startswith("as integer") for piece in shown), shown
    assert not any(piece.startswith("sequence(") for piece in shown), shown


def test_a_generated_sum_past_the_range_gets_no_declaration(tmp_path: Path) -> None:
    code, text = _said("run", str(_tables(tmp_path, "sum", 2**62, masked=False)))

    assert code == 1, text
    assert "smaller numbers" in text and "as decimal" not in text, text


def test_both_remedies_show_when_the_column_cannot_be_told() -> None:
    from decoy_engine import reasons

    from decoy.cli.gate import aggregate_fix

    class Refused(Exception):
        code = reasons.plan.DERIVED_AGGREGATE_NEEDS_TYPE
        path = "provider_config.column"
        reference = "v"

    aggregate = {"op": "sum", "column": "v"}
    config = {
        "tables": [
            {"name": "made", "generate_columns": [{"type": "derived_aggregate", **aggregate}]},
            {
                "name": "t",
                "columns": [{"strategy": "derived_aggregate", "provider_config": aggregate}],
            },
        ]
    }

    said = str(aggregate_fix(Refused(), config))

    assert "For a masked column:" in said and "For a generated column:" in said
