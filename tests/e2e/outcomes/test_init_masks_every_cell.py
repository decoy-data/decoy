"""Issue 59b: what `decoy init` scaffolds masks every cell, short codes included."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

CODES = ("I10", "B20", "E11.9", "J45.909", "F32.1")


def test_diagnosis_codes_of_any_length_are_all_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """After init and run no diagnosis cell keeps its source ICD-10 code."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "4d" * 32)
    rng = random.Random(59)
    source = pd.DataFrame({"diagnosis": [rng.choice(CODES) for _ in range(1000)]})
    source.to_csv("visits.csv", index=False)
    for args in (
        ["init", "visits.csv", "--has-header", "-o", "p.yaml"],
        ["run", "p.yaml", "--json"],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    out = pd.read_csv(written["path"], dtype=str, keep_default_na=False)
    assert len(out) == len(source)
    kept = source["diagnosis"][out["diagnosis"] == source["diagnosis"]].value_counts()
    assert kept.empty, f"cells that kept their code: {kept.to_dict()}"
