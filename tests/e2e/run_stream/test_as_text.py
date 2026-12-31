"""`as text`: a word such as `NA` in a CSV column stays a word."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

WORDS = ["NA", "null", "None", "n/a", "12", ""]


def _run(folder: Path, rules: str, *flags: str):
    rows = "".join(f"{i},{word},{word}\n" for i, word in enumerate(WORDS))
    (folder / "in.csv").write_text("id,kept,hidden\n" + rows, encoding="utf-8")
    (folder / "p.decoy").write_text(
        'decoy 1\n\npipeline {\n  mask t from csv("in.csv", header: true) to csv("t.csv") {\n'
        f"{rules}    keep id\n  }}\n}}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["run", "p.decoy", "--no-native", *flags])
    assert result.exit_code == 0, result.output
    with next(folder.rglob("t.csv")).open(encoding="utf-8", newline="") as handle:
        rows_out = list(csv.DictReader(handle))
    return [r["kept"] for r in rows_out], [r["hidden"] for r in rows_out]


@pytest.fixture(autouse=True)
def _here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


RULES = "    kept as text : passthrough\n    hidden as text : redact\n"


def test_words_stay_words_and_an_empty_field_stays_empty(tmp_path: Path) -> None:
    kept, hidden = _run(tmp_path, RULES)
    assert kept == WORDS
    assert hidden == ["REDACTED"] * 5 + [""]


def test_without_as_text_a_word_is_read_as_empty(tmp_path: Path) -> None:
    kept, _hidden = _run(tmp_path, "    keep kept\n    hidden : redact\n")
    assert kept[:2] == ["", ""]


def test_a_word_named_for_no_value_is_read_as_empty(tmp_path: Path) -> None:
    words = 'sentinel_to_null: {id: "sentinel/exact/v1", values: ["NA"]}'
    kept, _hidden = _run(
        tmp_path, f"    kept as text : passthrough({words})\n    hidden as text : redact\n"
    )
    assert kept == ["", *WORDS[1:]]


def test_a_text_column_also_runs_chunked(tmp_path: Path) -> None:
    kept, hidden = _run(tmp_path, RULES, "--chunked")
    assert kept == WORDS
    assert hidden == ["REDACTED"] * 5 + [""]
