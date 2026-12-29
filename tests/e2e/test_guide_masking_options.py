"""The examples of the text and date options in the masking guide run, and mask what they say."""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.lang import compile_text

_PAGE = Path(__file__).resolve().parents[2] / "docs" / "guides" / "decoy-language" / "02-masking.md"
_SNIPPET = re.compile(r"```decoy-mask\n(.*?)```", re.DOTALL)


def _snippets(heading: str) -> list[str]:
    section = _PAGE.read_text("utf-8").split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]
    return _SNIPPET.findall(section)


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rules: str, rows: list[dict[str, str]]
) -> list[dict[str, str]]:
    tmp_path.mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "ab" * 32)
    program = (
        'decoy 1\npipeline {\n  seed 1\n  mask t from csv("a.csv", header: true) to csv("b.csv") {\n'
        f"{rules}  }}\n}}\n"
    )
    compile_text(program)
    with (tmp_path / "a.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (tmp_path / "p.decoy").write_text(program, encoding="utf-8")
    argv = ["run", "p.decoy", "--mask-secret", "env:DECOY_MASK_SECRET", "--json"]
    result = CliRunner().invoke(app, argv)
    assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    with Path(written["path"]).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def test_the_date_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (rules,) = _snippets("Options of `date_shift` and `bucket_perturb`")
    rows = [
        {"admitted": "2024-03-05", "dob": "1980-05-17", "patient": "p1"},
        {"admitted": "2024-03-12", "dob": "1991-11-02", "patient": "p1"},
    ]
    out = _run(tmp_path, monkeypatch, rules, rows)
    shifts = [_day(o["admitted"]) - _day(r["admitted"]) for r, o in zip(rows, out, strict=True)]
    assert shifts[0] == shifts[1] and abs(shifts[0].days) <= 30
    for row, masked in zip(rows, out, strict=True):
        before, after = _day(row["dob"]), _day(masked["dob"])
        assert (after.year, (after.month - 1) // 3) == (before.year, (before.month - 1) // 3)
        assert after != before


def test_the_text_examples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plain, narrowed = _snippets("Options of `text_mask`")
    note = "ssn 123-45-6789 zip 60614 phone 312-555-0188 ok"
    masked = {}
    for name, rules in (("plain", plain), ("narrowed", narrowed)):
        (out,) = _run(tmp_path / name, monkeypatch, rules, [{"note": note}])
        masked[name] = out["note"]
        for value in ("123-45-6789", "60614", "312-555-0188", "ssn", "zip", "phone"):
            assert value not in masked[name]
    # The narrowed rule writes the token for the SSN: only the phone number is left as digits.
    assert len(re.findall(r"\d{3}-\d{2,3}-\d{4}", masked["narrowed"])) == 1
    assert len(re.findall(r"\d{3}-\d{2,3}-\d{4}", masked["plain"])) == 2


def test_a_plain_text_rule_writes_the_token_for_a_five_digit_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guide says so: with no `sub_floor_span` the run finishes."""
    rules = "note : text_mask"
    (out,) = _run(tmp_path, monkeypatch, rules, [{"note": "zip 60614 end"}])
    assert "60614" not in out["note"] and "[REDACTED]" in out["note"]
