"""Issue 59: `decoy init` says which columns may not fit the old schema once they are masked."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
ROWS = 2000
MARKER = "zqmarker"
_SUMMARY = re.compile(r"(\d+) of (\d+) columns? may not fit")
_SAYS = re.compile(r"becomes text|characters?\b|length can change|can repeat|is REDACTED")


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "4d" * 32)


def _card(rng: random.Random) -> str:
    """A made-up 16-digit number with a valid check digit."""
    digits = [4, *(rng.randrange(10) for _ in range(14))]
    total = sum(sum(divmod(d * (2 - i % 2), 10)) for i, d in enumerate(digits))
    return "".join(map(str, digits)) + str((10 - total % 10) % 10)


def _patients() -> pd.DataFrame:
    rng = random.Random(59)
    first = ["Ana", "Ben", "Carla", "Dev", "Elena", "Farid", "Grace", "Hugo", "Ines", "Jon"]
    last = ["Ng", "Okafor", "Petrov", "Quinn", "Rossi", "Silva", "Tanaka", "Umar", "Vega", "Wolf"]
    n = range(ROWS)
    return pd.DataFrame(
        {
            "patient_id": [100000 + i for i in n],
            "first_name": [rng.choice(first) for _ in n],
            "last_name": [rng.choice(last) for _ in n],
            "email": [f"p{i}.{rng.choice(last).lower()}@example.com" for i in n],
            "phone": [f"512-{rng.randrange(200, 999)}-{i:04d}" for i in n],
            "ssn": [f"{100 + i % 500}-{i % 89 + 10}-{1000 + i}" for i in n],
            "dob": [f"19{rng.randrange(40, 99)}-0{rng.randrange(1, 9)}-1{i % 9}" for i in n],
            "card_number": [_card(rng) for _ in n],
            "salary": rng.sample(range(30000, 100000), ROWS),
            "amount": [round(rng.uniform(1, 999), 2) for _ in n],
            "state": [rng.choice(["TX", "NY", "CA"]) for _ in n],
            "city": [rng.choice(["Austin", "Albany", "Fresno"]) for _ in n],
            "zip": [rng.choice(["78701", "12207", "93650"]) for _ in n],
            "status": [rng.choice(["open", "paid", "sent"]) for _ in n],
            "visits": [rng.randrange(1, 9) for _ in n],
        }
    )


def _write(frame: pd.DataFrame, fmt: str, name: str) -> str:
    path = f"{name}.{fmt}"
    if fmt == "csv":
        frame.to_csv(path, index=False)
    else:
        frame.to_parquet(path, index=False)
    return path


def _init(path: str, out: str, *flags: str) -> str:
    header = ["--has-header"] if path.endswith(".csv") else []
    result = runner.invoke(app, ["init", path, *header, "-o", out, *flags])
    assert result.exit_code == 0, result.output
    return result.stdout


def _noted(pipeline: str) -> dict[str, str]:
    """The note written beside each column of a YAML pipeline."""
    lines = Path(pipeline).read_text().splitlines()
    found = (re.match(r"\s*- name: (\w+)(?:\s+# (.*))?$", line) for line in lines)
    return {m.group(1): m.group(2) or "" for m in found if m}


def _output(pipeline: str) -> pd.DataFrame:
    result = runner.invoke(app, ["run", pipeline, "--json"])
    assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    if written["path"].endswith(".csv"):
        return pd.read_csv(written["path"], dtype=str, keep_default_na=False)
    return pd.read_parquet(written["path"]).astype(str)


def _is_number(values: pd.Series) -> bool:
    return bool(values.str.fullmatch(r"-?[0-9]+([.][0-9]+)?").all())


def _changes(before: pd.Series, after: pd.Series) -> set[str]:
    found = set()
    if _is_number(before) and not _is_number(after):
        found.add("type")
    if before.str.len().max() != after.str.len().max():
        found.add("length")
    if before.is_unique and not after.is_unique:
        found.add("unique")
    return found


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_each_column_that_changed_is_named_and_the_note_says_how(fmt: str) -> None:
    source = _patients()
    _init(_write(source, fmt, "patients"), "patients.yaml")
    notes, out = _noted("patients.yaml"), _output("patients.yaml")
    # The short note of a ZIP column says that a cell can be empty; its full note has the length.
    assert "can come out empty" in notes["zip"]
    document = json.loads(_init(f"patients.{fmt}", "again.yaml", "--json"))
    notes["zip"] += next(n["note"] for n in document["notes"] if n["column"] == "zip")
    words = {
        "type": re.compile(r"becomes text"),
        "length": re.compile(r"characters?\b|length can change|is REDACTED"),
        "unique": re.compile(r"can repeat|is REDACTED"),
    }
    missing = [
        (column, change, notes[column])
        for column in source.columns
        for change in _changes(source[column].astype(str), out[column])
        if not words[change].search(notes[column])
    ]
    assert missing == []


def test_a_column_that_keeps_its_shape_has_no_such_note() -> None:
    _init(_write(_patients(), "csv", "patients"), "patients.yaml")
    notes = _noted("patients.yaml")
    said = {c: notes[c] for c in ("card_number", "dob") if _SAYS.search(notes[c])}
    assert said == {}


def test_the_terminal_count_and_json_name_the_same_columns() -> None:
    path = _write(_patients(), "csv", "patients")
    terminal = " ".join(_init(path, "patients.yaml").split())
    document = json.loads(_init(path, "again.yaml", "--json"))
    in_json = {n["column"] for n in document["notes"] if "schema_fit" in n["kinds"]}
    in_file = {c for c, note in _noted("patients.yaml").items() if _SAYS.search(note)}
    assert in_json == in_file and in_json
    counted = _SUMMARY.search(terminal)
    assert counted, terminal
    assert (int(counted.group(1)), int(counted.group(2))) == (len(in_json), 15)


def test_no_value_reaches_the_terminal_the_notes_or_json() -> None:
    frame = pd.DataFrame(
        {c: [f"{MARKER}{i:05d}{c}" for i in range(200)] for c in _patients().columns}
    )
    path = _write(frame, "csv", "marked")
    shown = _init(path, "marked.yaml") + _init(path, "again.yaml", "--json")
    assert MARKER not in shown + Path("marked.yaml").read_text()


@pytest.mark.parametrize("prefix", ["", "A-"], ids=["six-digit", "text"])
def test_files_scanned_one_at_a_time_still_join(prefix: str) -> None:
    rng = random.Random(61)
    ids = [f"{prefix}{n}" for n in rng.sample(range(100000, 999999), 500)]
    customers = pd.DataFrame({"order_id": ids, "tier": [rng.choice("abc") for _ in ids]})
    refs = [rng.choice(ids) if i % 10 else "" for i in range(5000)]
    orders = pd.DataFrame({"order_id": refs, "state": [rng.choice("xy") for _ in refs]})
    out = {}
    for name, frame in (("customers", customers), ("orders", orders)):
        _init(_write(frame, "csv", name), f"{name}.yaml")
        out[name] = _output(f"{name}.yaml")["order_id"]
    masked = dict(zip(ids, out["customers"], strict=True))
    lost = sum(
        old != "" and masked[old] != new for old, new in zip(refs, out["orders"], strict=True)
    )
    blank = sum(old == "" and new != "" for old, new in zip(refs, out["orders"], strict=True))
    assert (out["customers"].nunique(), lost, blank) == (500, 0, 0)


def test_a_join_under_two_names_is_said_and_works_after_the_edit() -> None:
    rng = random.Random(62)
    ids = [str(n) for n in rng.sample(range(100000, 999999), 500)]
    refs = [rng.choice(ids) for _ in range(5000)]
    files = {
        "customers": pd.DataFrame({"id": ids, "tier": [rng.choice("abc") for _ in ids]}),
        "orders": pd.DataFrame({"customer_id": refs, "state": [rng.choice("xy") for _ in refs]}),
    }
    for name, frame in files.items():
        _init(_write(frame, "csv", name), f"{name}.yaml")
    assert re.search(r"join needs[^.\n]*namespace", Path("customers.yaml").read_text())
    text = Path("orders.yaml").read_text()
    edited, count = re.subn(r"namespace: customer_id\b", "namespace: id", text)
    assert count == 1, text
    Path("orders.yaml").write_text(edited)
    customers = _output("customers.yaml")["id"]
    masked = dict(zip(ids, customers, strict=True))
    out = _output("orders.yaml")["customer_id"]
    assert sum(masked[old] != new for old, new in zip(refs, out, strict=True)) == 0
