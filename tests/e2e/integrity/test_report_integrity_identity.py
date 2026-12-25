"""`decoy report integrity --config` compares every masked column with its source.

The detectors need about half of a column to match before they look at it, so a partly unmasked
column went unreported. A source cell that survives under `redact` is a fail (exit 4);
under any other masking strategy it is a warning, because an unchanged cell can be legitimate
there. `passthrough` columns are not findings. No cell value appears in any output.

Mutations: skipping the comparison turns the planted tests red; comparing inferred types instead
of text turns the numeric one red.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import mask_secret  # noqa: F401  (fixture)

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("mask_secret")
ROWS = 40
_MASKED_COLUMNS = ("contact", "ref", "code")


def _source_rows() -> list[dict[str, str]]:
    return [
        {
            "contact": f"canary{i:03d}@example.invalid",
            "ref": str(7000 + i),
            "code": str(100000000 + i),
            "amount": str(i),
            "note": f"canary note {i}",
        }
        for i in range(ROWS)
    ]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _project(root: Path, **column_overrides: dict[str, Any]) -> tuple[Path, Path]:
    """Run a mask job; return (pipeline, masked output)."""
    _write_csv(root / "source.csv", _source_rows())
    columns = {
        "contact": {"name": "contact", "strategy": "redact"},
        "ref": {"name": "ref", "strategy": "redact"},
        "code": {"name": "code", "strategy": "fpe", "namespace": "codes"},
        "amount": {"name": "amount", "strategy": "passthrough"},
        "note": {"name": "note", "strategy": "passthrough"},
    }
    columns.update(column_overrides)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": "env:DECOY_TEST_MASK_SECRET"},
        "sources": {"t1": csv_source(root / "source.csv")},
        "tables": [{"name": "t1", "columns": list(columns.values())}],
        "targets": {"t1": {"type": "file", "format": "csv", "path": str(root / "masked.csv")}},
    }
    path = root / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    result = runner.invoke(app, ["run", str(path), "--no-native"])
    assert result.exit_code == 0, result.output
    return path, root / "masked.csv"


def _plant(masked: Path, column: str, count: int) -> None:
    """Put the first `count` source cells of `column` back into the masked file."""
    with masked.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row, source in zip(rows[:count], _source_rows(), strict=False):
        row[column] = source[column]
    _write_csv(masked, rows)


def _integrity(cfg: Path, masked: Path) -> tuple[int, dict[str, Any], str]:
    source = cfg.parent / "source.csv"
    result = runner.invoke(
        app,
        [
            "report",
            "integrity",
            str(masked),
            "--source",
            str(source),
            "--config",
            str(cfg),
            "--json",
        ],
    )
    return result.exit_code, json.loads(result.stdout)["report"], result.output


def _identity(report: dict[str, Any], column: str) -> list[dict[str, Any]]:
    return [
        f
        for f in report["residual_pii"]
        if f["column"] == column and f["detector_id"] == "source_identity"
    ]


@pytest.mark.parametrize("planted", [1, 12])
def test_a_source_cell_under_redact_is_a_fail(tmp_path: Path, planted: int) -> None:
    cfg, masked = _project(tmp_path)
    _plant(masked, "contact", planted)

    code, report, output = _integrity(cfg, masked)

    assert code == 4, output
    (finding,) = _identity(report, "contact")
    assert finding["severity"] == "fail"
    assert finding["configured_strategy"] == "redact"
    assert finding["sample_match_count"] == planted
    assert report["fail_count"] == 1
    assert "canary" not in json.dumps(report)


def test_a_numeric_source_cell_in_a_mixed_column_is_found(tmp_path: Path) -> None:
    cfg, masked = _project(tmp_path)
    _plant(masked, "ref", 3)

    code, report, output = _integrity(cfg, masked)

    assert code == 4, output
    (finding,) = _identity(report, "ref")
    assert finding["sample_match_count"] == 3


def test_a_source_cell_under_another_strategy_is_a_warning(tmp_path: Path) -> None:
    cfg, masked = _project(tmp_path)
    _plant(masked, "code", 2)

    code, report, output = _integrity(cfg, masked)

    assert code == 0, output
    (finding,) = _identity(report, "code")
    assert finding["severity"] == "warning"


def test_a_clean_output_and_a_passthrough_column_have_no_identity_finding(tmp_path: Path) -> None:
    cfg, masked = _project(tmp_path)

    code, report, output = _integrity(cfg, masked)

    assert code == 0, output
    assert [f for f in report["residual_pii"] if f["detector_id"] == "source_identity"] == []


def test_a_source_cell_equal_to_the_redaction_text_is_not_a_finding(tmp_path: Path) -> None:
    contact = {"name": "contact", "strategy": "redact", "provider_config": {"redact_with": "7003"}}
    ref = {"name": "ref", "strategy": "redact", "provider_config": {"redact_with": "7003"}}
    cfg, masked = _project(tmp_path, contact=contact, ref=ref)

    code, report, output = _integrity(cfg, masked)

    assert code == 0, output
    assert _identity(report, "ref") == []


def test_redact_with_a_when_condition_is_a_warning(tmp_path: Path) -> None:
    note = {"name": "note", "strategy": "redact", "when": "amount == '1'"}
    cfg, masked = _project(tmp_path, note=note)

    code, report, output = _integrity(cfg, masked)

    assert code == 0, output
    (finding,) = _identity(report, "note")
    assert finding["severity"] == "warning"


def test_the_table_names_the_column(tmp_path: Path) -> None:
    cfg, masked = _project(tmp_path)
    _plant(masked, "contact", 12)

    result = runner.invoke(
        app,
        [
            "report",
            "integrity",
            str(masked),
            "--source",
            str(tmp_path / "source.csv"),
            "--config",
            str(cfg),
        ],
    )

    assert result.exit_code == 4, result.output
    assert "contact" in result.output
    assert "canary" not in result.output
