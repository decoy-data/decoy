"""INIT-REVIEW-QUIET C1: each scan note sits beside its line, and `--json` carries the long note.

Mutations (M-C1x) are named in each docstring; the build report lists how each one ended.
"""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest
from decoy_engine.profiling import note_legend
from decoy_engine.profiling.starter import NoteKind
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._display import WITHHELD
from decoy.lang import format_text
from tests.e2e.conftest import FakeModels

if TYPE_CHECKING:
    from decoy_engine.profiling import StarterConfig

runner = CliRunner()
D2 = re.compile(r"(\d+) note\(s\) name a table or column that is not a plain word")


def _init(*args: str):
    return runner.invoke(app, ["init", *args])


def _text(result) -> str:
    return result.output + result.stderr


def _strings(value: object) -> list[str]:
    """Every string in a decoded JSON value, keys included."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (*_strings(k), *_strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    path = tmp_path / "work"
    path.mkdir()
    monkeypatch.chdir(path)
    return path


def _people(work: Path) -> None:
    rows = ["id,email,dob,notes"]
    rows += [
        f"{i},user{i}@example.invalid,19{70 + i % 30}-0{1 + i % 9}-1{i % 9},free text {i}"
        for i in range(200)
    ]
    (work / "people.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def _ints(header: str, start: int = 101) -> str:
    return f"{header}\n" + "".join(f"{i}\n" for i in range(start, start + 50))


def test_init_output_is_a_fmt_fixed_point(work: Path) -> None:
    """M-C1i writes the note with its own spacing instead of the printer's `_beside`."""
    _people(work)
    (work / "orders.csv").write_text(
        "order_id,customer_id,amount\n" + "\n".join(f"{i},{i % 7},{i}.5" for i in range(50)) + "\n"
    )
    (work / "x # y.csv").write_text(
        'a: b # c,-x,"""q"""\n' + "alpha,beta,gamma\n" * 30, encoding="utf-8"
    )
    for sources in (("people.csv", "orders.csv"), ("x # y.csv",)):
        assert _init(*sources, "--has-header", "-o", "p.decoy", "-y").exit_code == 0
        text = (work / "p.decoy").read_text(encoding="utf-8")
        assert format_text(text) == text


def test_header_legend_lists_exactly_the_kinds_used(work: Path, fake_models: FakeModels) -> None:
    """M-C1h builds the legend from every kind; M-C1j passes the long notes to the writer, which
    puts a model id in a line twice."""
    _people(work)
    result = _init("people.csv", "--has-header", "--detectors", "ner,classifier", "-o", "p.decoy")
    assert result.exit_code == 0, _text(result)
    as_json = _init(
        "people.csv", "--has-header", "--detectors", "ner,classifier", "-o", "q.decoy", "--json"
    )
    kinds = {NoteKind(k) for n in json.loads(as_json.stdout)["notes"] for k in n["kinds"]}
    text = (work / "p.decoy").read_text(encoding="utf-8")

    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("# The note at the end"))
    legend = []
    for ln in lines[start + 1 :]:
        if not ln.startswith("#   "):
            break
        legend.append(ln.removeprefix("#   "))
    assert tuple(legend) == note_legend(kinds)
    for model in ("lgbm-v1", "en_core_web_sm"):
        assert text.count(model) == 1
        assert model in next(ln for ln in lines if ln.startswith("# Detectors that ran:"))


def test_json_notes_withhold_only_what_shown_would_withhold(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-C1a prints the raw column; M-C1g also checks the slot's own column for the note text;
    M-C1k counts every note as withheld."""
    import decoy_engine.profiling as profiling

    real = profiling.starter_config
    built: list[StarterConfig] = []

    def spy(*args: object, **kwargs: object) -> StarterConfig:
        built.append(real(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(profiling, "starter_config", spy)
    (work / "x # y.csv").write_text(
        'a: b # c,-x,"""q"""\n' + "alpha,beta,gamma\n" * 30, encoding="utf-8"
    )
    result = _init("x # y.csv", "--has-header", "-o", "p.decoy", "--json")
    assert result.exit_code == 0, _text(result)
    doc = json.loads(result.stdout)

    seen = _strings({k: v for k, v in doc.items() if k != "sources"})
    for hostile in ("a: b # c", "a: b", "-x", '"q"'):
        assert not any(hostile in s for s in seen), hostile
    assert len(doc["notes"]) == 3
    assert all(n["column"] == WITHHELD for n in doc["notes"])
    assert [n["note"] for n in doc["notes"]] == list(built[0].notes.values())
    plain = _init("x # y.csv", "--has-header", "-o", "q.decoy")
    assert plain.exit_code == 0 and D2.search(" ".join(_text(plain).split())) is None
    assert sum(n["note"] == WITHHELD for n in doc["notes"]) == 0
    text = (work / "p.decoy").read_text(encoding="utf-8")
    assert "a: b # c" in text  # the file keeps every name


_LONG = "partner_" + "x" * 62  # a bare word of 70 characters: over the display limit of 64


@pytest.mark.parametrize(
    ("safe", "partner", "forbidden"),
    [
        ("a.csv", ("b.csv", "Customer ID"), "Customer ID"),
        ("orders.csv", (f"{_LONG}.csv", "customer_id"), _LONG),
    ],
    ids=["column", "table"],
)
def test_shared_partner_note_is_withheld(
    work: Path, safe: str, partner: tuple[str, str], forbidden: str
) -> None:
    """M-C1c checks only the slot itself; M-C1l drops the count line; M-C1m counts every note."""
    (work / safe).write_text(
        "customer_id,amount\n" + "".join(f"{i},{i - 100}\n" for i in range(101, 151)),
        encoding="utf-8",
    )
    (work / partner[0]).write_text(_ints(partner[1]), encoding="utf-8")
    files = (safe, partner[0])

    as_json = _init(*files, "--has-header", "-o", "p.decoy", "--json")
    plain = _init(*files, "--has-header", "-o", "h.decoy")

    assert as_json.exit_code == 0 and plain.exit_code == 0, _text(as_json) + _text(plain)
    doc = json.loads(as_json.stdout)
    assert doc["link_candidate_count"] == 1
    table = Path(safe).stem
    [shared] = [n for n in doc["notes"] if n["table"] == table and n["column"] == "customer_id"]
    assert shared["kinds"][0] == "shared_key" and shared["note"] == WITHHELD
    withheld = sum(n["note"] == WITHHELD for n in doc["notes"])
    assert withheld == 2 and len(doc["notes"]) == 3
    [amount] = [n for n in doc["notes"] if n["column"] == "amount"]
    assert amount["note"] != WITHHELD
    counted = D2.search(" ".join(_text(plain).split()))
    assert counted is not None, _text(plain)
    assert int(counted[1]) == withheld
    assert not any(forbidden in s for s in _strings(doc["notes"]))
    assert forbidden not in counted[0]
    text = (work / "p.decoy").read_text(encoding="utf-8")
    assert re.search(r"customer_id\s+: hash in customer_id \?  # shared key with", text)


def test_a_safe_pair_and_a_spaced_file_name_keep_their_long_notes(work: Path) -> None:
    for name in ("orders.csv", "customers.csv", "my orders.csv"):
        (work / name).write_text(_ints("customer_id"), encoding="utf-8")

    safe = _init("orders.csv", "customers.csv", "--has-header", "-o", "p.decoy", "--json")
    spaced = _init("orders.csv", "my orders.csv", "--has-header", "-o", "q.decoy", "--json")
    spaced_plain = _init("orders.csv", "my orders.csv", "--has-header", "-o", "r.decoy")

    for result in (safe, spaced):
        assert result.exit_code == 0, _text(result)
        assert all(n["note"] != WITHHELD for n in json.loads(result.stdout)["notes"])
    assert any(n["note"].startswith("Likely shared key:") for n in json.loads(safe.stdout)["notes"])
    assert any("my_orders.customer_id" in n["note"] for n in json.loads(spaced.stdout)["notes"])
    assert D2.search(" ".join(_text(spaced_plain).split())) is None


def test_a_missing_reason_exits_3_and_writes_nothing(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-C1d drops the missing-reason check: the mark would lose its note without a word."""
    import decoy_engine.profiling as profiling

    real = profiling.starter_config

    def lose_one(*args: object, **kwargs: object) -> StarterConfig:
        built = real(*args, **kwargs)
        slot = next(s for s in built.notes if s[1])
        kept = {s: r for s, r in built.reasons.items() if s != slot}
        return dataclasses.replace(built, reasons=MappingProxyType(kept))

    monkeypatch.setattr(profiling, "starter_config", lose_one)
    (work / "t.csv").write_text("zq_alpha_col,zq_beta_col\n" + "alpha,beta\n" * 30)

    result = _init("t.csv", "--has-header", "-o", "p.decoy")

    assert result.exit_code == 3, _text(result)
    assert "the scan notes do not match the suggested lines" in " ".join(_text(result).split())
    assert not (work / "p.decoy").exists()
    assert "zq_alpha_col" not in _text(result) and "zq_beta_col" not in _text(result)
