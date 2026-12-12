"""AT-C2a to AT-C2e: model evidence on `decoy scan` (INIT-SCAN-SCAFFOLD C12, plan 4.2).

The fake models of `tests/e2e/conftest.py` fix the scores; the engine scan runs on real files.
`email` carries a classifier hit and an NER hit, `notes` an NER hit, `id` none.

- AT-C2a: `--show-fields` prints one evidence line per hit (regex first) with the real bucket
  label, and `--json` field records hold the same `model_hits` the saved core holds.
- AT-C2b: `--json` has `model_hit_count` (a field with two hits counts once); the card has the
  summary line only when a model ran.
- AT-C2c: a marker in every cell reaches no output, though the profile sample holds it.
- AT-C2d: the saved core of a fixed scan does not change.
- AT-C2e: a failed scan prints the class name and code under `-v` and no traceback.

Mutations: M-C2a (drop `model_hits` from `safe_field_record`), M-C2b (count hits, not fields),
M-C2c (copy a profile sample into a shown field), M-C2d (add a member to the saved core), M-C2e
(print the traceback under `-v`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, NoReturn
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.conftest import FakeModels

runner = CliRunner()
MARKER = "MARKER-7f3a"
CLASSIFIER_LINE = "classifier lgbm-v1 0.1.0: email (band high)"
NER_LINE = "ner en_core_web_sm 3.8.0: person_name (rate >=50%)"
FIXTURE = Path(__file__).parent / "core_base.json"


@pytest.fixture
def people(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "people.csv"
    rows = ["id,email,notes"] + [f"{i},user{i}@example.invalid,note {i}" for i in range(20)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def marker_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "marker.csv"
    path.write_text("email,notes\n" + f"{MARKER},{MARKER}\n" * 20, encoding="utf-8")
    return path


def _scan(path: Path, *args: str):
    return runner.invoke(app, ["scan", path.name, "--has-header", *args])


def _flat(text: str) -> str:
    return " ".join(text.split())


def _fields(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["name"]: f for f in doc["fields"]}


# --- AT-C2a ------------------------------------------------------------------------------------


def test_json_fields_hold_the_model_hits_of_the_saved_core(
    people: Path, fake_models: FakeModels
) -> None:
    result = _scan(
        people, "--detectors", "classifier,ner", "--show-fields", "--json", "--output", "scan.json"
    )

    assert result.exit_code == 0, result.output
    shown = _fields(json.loads(result.stdout))
    core = json.loads(Path("scan.json").read_text(encoding="utf-8"))
    saved = {f["name"]: f["model_hits"] for f in core["tables"][0]["fields"]}
    assert {name: f["model_hits"] for name, f in shown.items()} == saved
    assert [h["source"] for h in saved["email"]] == ["classifier", "ner"]
    assert [h["source"] for h in saved["notes"]] == ["ner"]
    assert saved["id"] == []


def test_the_card_prints_one_evidence_line_per_hit_regex_first(
    people: Path, fake_models: FakeModels
) -> None:
    result = _scan(people, "--detectors", "classifier,ner", "--show-fields")

    assert result.exit_code == 0, result.output
    lines = [line.strip() for line in result.stdout.splitlines()]
    email = lines.index("email")
    assert lines[email + 1 : email + 4] == ["regex: email", CLASSIFIER_LINE, NER_LINE]
    notes = lines.index("notes")
    assert lines[notes + 1] == NER_LINE
    assert "id" not in lines


# --- AT-C2b ------------------------------------------------------------------------------------


def test_json_counts_a_field_with_two_hits_once(people: Path, fake_models: FakeModels) -> None:
    result = _scan(people, "--detectors", "classifier,ner", "--json")

    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout)
    assert doc["model_hit_count"] == 2
    assert "fields" not in doc


def test_a_regex_only_scan_counts_none_and_prints_no_summary_line(people: Path) -> None:
    doc = json.loads(_scan(people, "--json").stdout)
    card = _scan(people)

    assert doc["model_hit_count"] == 0
    assert "Model hits" not in card.stdout


def test_the_card_summary_line_counts_fields_per_source(
    people: Path, fake_models: FakeModels
) -> None:
    result = _scan(people, "--detectors", "classifier,ner")

    assert result.exit_code == 0, result.output
    assert "Model hits 2 fields (classifier 1, ner 2)" in _flat(result.stdout)


def test_a_model_that_found_nothing_still_prints_the_summary_line(
    people: Path, fake_models: FakeModels
) -> None:
    other = people.with_name("plain.csv")
    other.write_text("a,b\n1,2\n3,4\n", encoding="utf-8")

    card = _scan(other, "--detectors", "classifier,ner")

    assert "Model hits 0 fields (classifier 0, ner 0)" in _flat(card.stdout)


def test_several_tables_sum_the_count_and_keep_it_per_table(
    people: Path, fake_models: FakeModels
) -> None:
    people.with_name("orders.csv").write_text("id,total\n1,5\n2,6\n", encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "scan",
            "people.csv",
            "orders.csv",
            "--has-header",
            "--detectors",
            "classifier,ner",
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout)
    assert doc["model_hit_count"] == 2
    assert [t["model_hit_count"] for t in doc["tables"]] == [2, 0]


# --- AT-C2c ------------------------------------------------------------------------------------


def test_a_marker_in_the_profile_sample_reaches_no_output(
    marker_csv: Path, fake_models: FakeModels
) -> None:
    from decoy.cli.scanning import _multi

    seen: list[str] = []
    real = _multi.scan_descriptors

    def spy(*args: object, **kwargs: object) -> object:
        run = real(*args, **kwargs)
        seen.append(repr([f.top_values for f in run.result.tables[0].profile.fields]))
        return run

    with mock.patch.object(_multi, "scan_descriptors", spy):
        card = _scan(marker_csv, "--detectors", "classifier,ner", "--show-fields", "-v")
        doc = _scan(
            marker_csv,
            "--detectors",
            "classifier,ner",
            "--show-fields",
            "--json",
            "--output",
            "s.json",
        )

    assert seen and all(MARKER in text for text in seen), "the profile sample must hold the marker"
    assert CLASSIFIER_LINE in _flat(card.stdout) and NER_LINE in _flat(card.stdout)
    shown = _fields(json.loads(doc.stdout))
    assert [h["source"] for h in shown["email"]["model_hits"]] == ["classifier", "ner"]
    saved = Path("s.json").read_bytes().decode("utf-8")
    for text in (card.stdout, card.stderr, doc.stdout, doc.stderr, saved):
        assert MARKER not in text


# --- AT-C2d ------------------------------------------------------------------------------------


def test_the_saved_core_of_a_fixed_scan_does_not_change(
    people: Path, fake_models: FakeModels
) -> None:
    result = _scan(people, "--detectors", "classifier,ner", "--output", "scan.json")

    assert result.exit_code == 0, result.output
    core = json.loads(Path("scan.json").read_text(encoding="utf-8"))
    # Each volatile member must exist and be text before it is replaced, so dropping one fails.
    assert isinstance(core["scanned_at"], str) and isinstance(core["engine_version"], str)
    for table in core["tables"]:
        assert isinstance(table["descriptor"]["path"], str)
        table["descriptor"]["path"] = "NORMALIZED"
    normalized = {**core, "scanned_at": "NORMALIZED", "engine_version": "NORMALIZED"}
    assert normalized == json.loads(FIXTURE.read_text(encoding="utf-8"))


# --- AT-C2e ------------------------------------------------------------------------------------


class ScanBoom(Exception):
    """An unclassified failure whose message and frame hold a cell value."""


def _explode(*_: object, **__: object) -> NoReturn:
    held = MARKER  # a frame local the traceback would show
    raise ScanBoom(f"cell {held} broke the scan")


@pytest.mark.parametrize(
    "args", [(), ("-v",), ("-v", "--json")], ids=["plain", "verbose", "verbose_json"]
)
def test_a_failed_scan_prints_class_and_code_and_no_traceback(
    marker_csv: Path, args: tuple[str, ...]
) -> None:
    with mock.patch("decoy_engine.scan_sources", _explode):
        result = _scan(marker_csv, *args)

    assert result.exit_code == 3, result.output
    out = result.stdout + result.stderr
    assert "scan failed: Exception" in out and "unexpected_error" in out
    assert MARKER not in out and "raceback" not in out
    if "--json" in args:
        doc = json.loads(result.stdout)
        assert doc["error"] == "scan failed: Exception" and doc["code"] == "unexpected_error"


def test_a_real_engine_scan_failure_carries_scan_source_failed(
    marker_csv: Path,
) -> None:
    """The real engine error (a CSV read as Parquet), not a stand-in: the adapter names it."""
    result = _scan(marker_csv, "--format", "parquet", "--json")

    assert result.exit_code == 3, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "scan_source_failed"
    assert MARKER not in result.stdout + result.stderr
