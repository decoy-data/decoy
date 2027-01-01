"""A run that stops on the data says which column and what to change."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.first_mistakes._jobs import DATA_MARKER, JOB_MARKER, both, job, redact

D = DATA_MARKER


def _column(name: str, strategy: str, **config: object) -> dict[str, Any]:
    made: dict[str, Any] = {"name": name, "strategy": strategy, "namespace": "n"}
    return made | ({"provider_config": config} if config else {})


def _error(found: dict[str, str]) -> tuple[str, str]:
    document = json.loads(found["run json"])
    return document["error"], document["hint"]


def _filtered(expression: str, columns: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    step = {"op": "filter", "expression": expression}
    return job(columns, table={"transforms": [step]})


CASES: dict[str, tuple[dict[str, Any], str, str, str]] = {
    "values that are not dates": (
        job([_column("email", "date_shift", date_format="%Y-%m-%d")]),
        f"email\n{D}\n",
        "Table 't', column 'email': 1 row holds a value that `date_shift` cannot use.",
        "Check that `provider_config.date_format` matches the values, or fix those values.",
    ),
    "a filter on a missing column": (
        _filtered(f"nope == '{JOB_MARKER}'"),
        f"email\n{D}\n",
        "The filter of table 't' could not be evaluated.",
        "Check that each column the filter names is in the table. A column from a CSV file is "
        "text: compare it with a quoted word (text order), or declare its type to compare "
        "numbers.",
    ),
    "a value too short for fpe": (
        job([_column("email", "fpe", charset="digits")]),
        "email\n1\n",
        "A value in an `fpe` column is too short to encrypt. The `fpe` column is t.email.",
        "`fpe` needs at least 6 digits, or as many characters of its charset as give a million "
        "combinations. Use `hash` or `redact` for a column with short values.",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_run_names_the_column_and_the_next_step(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config, data, error, hint = CASES[name]
    found = both(tmp_path, monkeypatch, caplog, config, data=data)
    assert found["run exit"] == "3", found["run text"]
    assert _error(found) == (error, hint)
    assert hint in found["run text"]


def test_the_numbers_of_the_fpe_hint_are_the_engines() -> None:
    from decoy_engine.transforms import _ff1

    hint = CASES["a value too short for fpe"][3]
    assert _ff1.FF1_MIN_DOMAIN == 1_000_000 and "a million combinations" in hint
    assert f"at least {_ff1.min_domain_length(10)} digits" in hint


def test_a_declared_number_compares_as_a_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    age = {
        "name": "age",
        "strategy": "passthrough",
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1"},
    }
    config = _filtered("age > 30", [redact("email"), age])
    found = both(tmp_path, monkeypatch, caplog, config, data="email,age\na,9\nb,40\nc,100\n")
    assert found["run exit"] == "0", found["run text"]
