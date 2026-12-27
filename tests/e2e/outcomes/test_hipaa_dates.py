"""Issue 56: the hipaa template on a file with three visits per patient (made-up data)."""

from __future__ import annotations

import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

DATES = ("dob", "admission_date", "discharge_date")
SECRET, OTHER_SECRET = "1a" * 32, "2b" * 32


def _source() -> pd.DataFrame:
    rng = random.Random(56)
    rows = []
    for p in range(200):
        dob = date(1940, 1, 1) + timedelta(days=rng.randrange(20000))
        person = {
            "first_name": f"Zqfirst{p:04d}",
            "last_name": f"Zqlast{p:04d}",
            "street": f"{p + 1} Zq Road",
            "city": "Zqville",
            "zip": f"{rng.randrange(10001, 99000):05d}",
            "dob": dob.isoformat(),
            "phone": f"312-555-{p:04d}",
            "fax": f"773-555-{p:04d}",
            "email": f"zq{p:04d}@example.com",
            "ssn": f"9{p % 90 + 10}-{p % 89 + 10}-{p + 1000}",
            "mrn": f"MRNQ{rng.randrange(100000, 999999)}{p:03d}",
            "health_plan_id": f"HP{p:06d}",
            "account_number": f"AC{p:08d}",
            "license_number": f"LIC{p:06d}",
            "vehicle_id": f"1HGCM82633A{p:06d}",
            "device_id": f"DEV{p:06d}",
            "url": f"https://example.com/p/{p}",
            "ip_address": f"10.0.{p // 250}.{p % 250 + 1}",
            "biometric_id": f"BIO{p:06d}",
        }
        for visit in range(3):
            admitted = date(2024, 1, 10) + timedelta(days=visit * 120 + rng.randrange(90))
            rows.append(
                person
                | {
                    "admission_date": admitted.isoformat(),
                    "discharge_date": (admitted + timedelta(days=rng.randrange(15))).isoformat(),
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", SECRET)
    result = runner.invoke(app, ["init", "--preset", "hipaa", "-o", "pipeline.yaml", "--quiet"])
    assert result.exit_code == 0, result.output


def _run(*flags: str):
    return runner.invoke(app, ["run", "pipeline.yaml", *flags])


def _mask_to_file(source: pd.DataFrame) -> Path:
    """Run the pipeline and return the file `run --json` says it wrote."""
    source.to_csv("patients.csv", index=False)
    result = _run("--json")
    assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    return Path(written["path"])


def _mask(source: pd.DataFrame) -> pd.DataFrame:
    out = pd.read_csv(_mask_to_file(source), dtype=str, keep_default_na=False)
    assert len(out) == len(source)
    return out


def _wrote_output() -> list[Path]:
    return list(Path().rglob("patients_masked*"))


def _moved(source: pd.DataFrame, out: pd.DataFrame, column: str) -> pd.Series:
    """Days each row's date moved."""
    return (pd.to_datetime(out[column]) - pd.to_datetime(source[column])).dt.days


def test_stay_length_is_unchanged_and_never_negative():
    """Discharge minus admission is the same as in the source on every row."""
    source = _source()
    out = _mask(source)
    before, after = (
        (pd.to_datetime(f["discharge_date"]) - pd.to_datetime(f["admission_date"])).dt.days
        for f in (source, out)
    )
    changed, negative = int((before != after).sum()), int((after < 0).sum())
    assert (changed, negative) == (0, 0), f"{changed} stays changed, {negative} negative"


def test_each_patient_moves_by_one_number_of_days():
    """All dates of a patient move together, and patients do not all move alike."""
    source = _source()
    out = _mask(source)
    moved = pd.concat(
        [pd.DataFrame({"mrn": source["mrn"], "days": _moved(source, out, c)}) for c in DATES]
    )
    per_patient = moved.groupby("mrn")["days"].nunique()
    mixed = int((per_patient > 1).sum())
    assert mixed == 0, f"{mixed} of {len(per_patient)} patients have dates that moved differently"
    assert moved["days"].nunique() > 1


def test_dates_change_and_identifiers_are_gone():
    """No date column is left as it was, and no source mrn, name or ssn is in the output."""
    source = _source()
    written = _mask_to_file(source)
    out = pd.read_csv(written, dtype=str, keep_default_na=False)
    for column in DATES:
        unchanged = int((out[column] == source[column]).sum())
        assert unchanged < len(source), f"{column}: all {unchanged} dates unchanged"
    text = written.read_text()
    for column in ("mrn", "first_name", "last_name", "ssn"):
        left = [value for value in source[column].unique() if value in text]
        assert not left, f"{len(left)} source {column} values are in the output"


def test_same_secret_repeats_and_another_secret_differs(monkeypatch: pytest.MonkeyPatch):
    """Same input and secret give the same file; another secret gives other dates."""
    source = _source()
    first_file = _mask_to_file(source)
    assert _mask_to_file(source).read_bytes() == first_file.read_bytes()
    first = pd.read_csv(first_file, dtype=str, keep_default_na=False)
    monkeypatch.setenv("DECOY_MASK_SECRET", OTHER_SECRET)
    other = _mask(source)
    for column in DATES:
        assert (first[column] != other[column]).any(), f"{column} ignores the secret"


def test_file_without_mrn_stops_before_output():
    """A file with no mrn column is refused and nothing is written."""
    _source().drop(columns="mrn").to_csv("patients.csv", index=False)
    result = _run()
    assert result.exit_code != 0, result.output
    assert not _wrote_output()


def test_deleting_the_mrn_rule_stops_and_says_what_to_do():
    """With mrn deleted but dates grouped by it, the run stops and names both fixes."""
    pipeline = yaml.safe_load(Path("pipeline.yaml").read_text())
    table = pipeline["tables"][0]
    table["columns"] = [c for c in table["columns"] if c["name"] != "mrn"]
    for column in table["columns"]:
        if column["name"] in DATES:
            column["provider_config"]["group_by"] = "mrn"
    Path("pipeline.yaml").write_text(yaml.safe_dump(pipeline, sort_keys=False))
    _source().to_csv("patients.csv", index=False)
    result = _run()
    assert result.exit_code != 0, f"the run did not stop: {result.output}"
    assert not _wrote_output()
    message = result.output.lower()
    for word in (r"\bmrn\b", r"\badd", r"\bremove", r"\bgroup_by\b"):
        assert re.search(word, message), f"message lacks {word}: {result.output}"
