"""A `date_shift` row with no group value: what the warning says, also for a preserved date."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, mask_secret  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("mask_secret")


def test_the_warning_counts_rows_and_claims_no_shift_for_a_preserved_date(tmp_path: Path) -> None:
    source = tmp_path / "visits.csv"
    pd.DataFrame(
        {"mrn": ["m1", "", ""], "visit": ["2024-03-01", "1900-01-01", "2024-03-05"]}
    ).to_csv(source, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"visits": csv_source(source)},
        "tables": [
            {
                "name": "visits",
                "columns": [
                    {"name": "mrn", "strategy": "passthrough"},
                    {
                        "name": "visit",
                        "strategy": "date_shift",
                        "namespace": "d",
                        "provider_config": {
                            "min_days": -30,
                            "max_days": 30,
                            "date_format": "%Y-%m-%d",
                            "group_by": "mrn",
                            "preserve_values": ["1900-01-01"],
                        },
                    },
                ],
            }
        ],
        "targets": {"visits": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = CliRunner().invoke(app, ["run", str(pipeline), "--json"])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    (warning,) = [w for w in document["warnings"] if w["code"] == "date_shift_group_value_empty"]
    assert warning["detail"]["rows"] == 2
    assert warning["message"].startswith("2 rows in table visits have no value in mrn")
    assert "was shifted" not in warning["message"]
    (written,) = document["outputs"]
    assert pd.read_csv(written["path"], dtype=str)["visit"][1] == "1900-01-01"
