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
        "`fpe` needs at least 6 digits to encrypt, or as many characters of its charset as give "
        "a million combinations. A kept prefix or check digit does not count. Use `hash` or "
        "`redact` for a column with short values.",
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


@pytest.mark.parametrize(("value", "exit_code"), (("123456", "0"), ("12345", "3")))
def test_the_fpe_hint_gives_the_shortest_number_that_works(
    value: str,
    exit_code: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert "at least 6 digits" in CASES["a value too short for fpe"][3]
    config = job([_column("email", "fpe", charset="digits")])
    found = both(tmp_path, monkeypatch, caplog, config, data=f"email\n{value}\n")
    assert found["run exit"] == exit_code, found["run text"]


@pytest.mark.parametrize("more", (1, 2), ids=("one nested rule more", "two nested rules more"))
def test_a_column_is_named_only_when_the_job_has_one_fpe_rule(more: int) -> None:
    from decoy.cli.run._next_steps import next_step

    nested = [{"path": f"$.a{i}", "strategy": "fpe"} for i in range(more)]
    columns = [
        {"name": "healthy", "strategy": "fpe"},
        {"name": "doc", "strategy": "nested", "provider_config": {"rules": nested}},
    ]
    error = next_step(_Short(), {"tables": [{"name": "t", "columns": columns}]})
    assert error is not None
    assert "healthy" not in str(error[0]) and "doc" not in str(error[0])


class _Short(Exception):
    code = "fpe_unencryptable_domain"
    strategy = "fpe"


def test_rows_are_counted_once_however_many_cells_of_them_failed() -> None:
    from decoy_engine.errors import RowErrorsFailedError

    from decoy.cli.run._next_steps import next_step

    class _Record:
        table, column, trigger = "t", "doc", "format_error"

        def __init__(self, row: int) -> None:
            self.row_index = row

    failed = RowErrorsFailedError((_Record(0), _Record(0), _Record(1)))
    config = {"tables": [{"name": "t", "columns": [{"name": "doc", "strategy": "nested"}]}]}
    step = next_step(failed, config)
    assert step is not None and "2 rows hold a value" in str(step[0])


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
