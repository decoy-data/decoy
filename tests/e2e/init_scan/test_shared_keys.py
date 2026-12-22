"""INIT-FK-KEYS part P: `decoy init --json` counts shared and unique key columns.

AT-C9 reads only what the CLI writes from the engine's starter config: the `suggestion_counts`
keys and their order, the key column counts and `link_candidate_count`. Mutation: a CLI tuple
that lacks `shared_key` raises `KeyError` on the first shared key column, and a
`link_candidate_count` fixed at 0 fails the last assertion.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from decoy_engine.profiling import DECIDED_BY
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.conftest import FakeModels
from tests.e2e.init_scan.conftest import clear_marks, columns_of, hashed_namespace

runner = CliRunner()
KINDS = ("decoy", "yaml")
LIKELY = "shared key with"
GOLDEN = Path(__file__).parents[2] / "fixtures" / "init_scaffold" / "three-sources.decoy"
SUMMARY = "shared key group(s)"
ENVELOPE_KEYS = {
    "command",
    "status",
    "out",
    "mode",
    "sources",
    "table_count",
    "column_count",
    "suggestion_counts",
    "review_count",
    "link_candidate_count",
    "detectors",
    "notes",
}


def _init(*args: str):
    return runner.invoke(app, ["init", *args, "--has-header"])


def _text(result) -> str:
    return result.output + result.stderr


def test_json_counts_the_shared_keys(keyed: Path) -> None:
    result = runner.invoke(
        app, ["init", "customers.csv", "orders.csv", "--has-header", "-o", "p.decoy", "--json"]
    )

    assert result.exit_code == 0, result.output + result.stderr
    doc = json.loads(result.stdout)
    counts = doc["suggestion_counts"]
    assert tuple(counts) == DECIDED_BY
    assert counts["shared_key"] == 2  # customers.customer_id and orders.customer_id
    # Engine 0.28.15 never sets `inferred_key="unique"`, so `unique_key` is 0 until the engine
    # builds that rule. The key must exist and count, which is what the CLI owns.
    assert isinstance(counts["unique_key"], int)
    assert doc["link_candidate_count"] == 1  # one group


def test_the_notes_member_has_one_object_per_review(keyed: Path) -> None:
    """M-C1n drops `notes` from the envelope."""
    result = runner.invoke(
        app, ["init", "customers.csv", "orders.csv", "--has-header", "-o", "p.decoy", "--json"]
    )

    assert result.exit_code == 0, result.output + result.stderr
    doc = json.loads(result.stdout)
    assert len(doc["notes"]) == doc["review_count"] > 0
    assert all(set(n) == {"table", "column", "kinds", "note"} for n in doc["notes"])
    shared = [n for n in doc["notes"] if n["column"] == "customer_id"]
    assert len(shared) == 2 and all(n["kinds"][0] == "shared_key" for n in shared)


# --- AT-C1a, AT-C2 -----------------------------------------------------------------------------


def test_decoy_scaffold_hashes_both_shared_keys_in_one_namespace(keyed: Path) -> None:
    """M-C1 (the engine returns no group) leaves truncate or redact on both lines."""
    result = _init("customers.csv", "orders.csv", "-o", "p.decoy")
    assert result.exit_code == 0, _text(result)

    text = (keyed / "p.decoy").read_text(encoding="utf-8")
    lines = text.splitlines()
    at = [
        i
        for i, line in enumerate(lines)
        if line.startswith("    customer_id : hash in customer_id ?  # ")
    ]
    assert len(at) == 2, text
    for i in at:
        assert lines[i].split("?  # ", 1)[1].startswith(LIKELY), lines[i]
    assert "customer_id : truncate" not in text and "customer_id : redact" not in text


def test_yaml_scaffold_hashes_both_shared_keys_in_one_namespace(keyed: Path) -> None:
    result = _init("customers.csv", "orders.csv", "-o", "pipeline.yaml")
    assert result.exit_code == 0, _text(result)

    text = (keyed / "pipeline.yaml").read_text(encoding="utf-8")
    columns = columns_of("yaml", text)
    want = {"name": "customer_id", "strategy": "hash", "namespace": "customer_id"}
    for table in ("customers", "orders"):
        mapping, note = columns[(table, "customer_id")]
        assert mapping == want
        assert note.startswith(LIKELY), note
    assert "relationships" not in yaml.safe_load(text)


# --- AT-C3 -------------------------------------------------------------------------------------


@pytest.fixture
def three_tables(keyed: Path) -> Path:
    (keyed / "invoices.csv").write_text(
        "invoice_id,customer_id,order_id,total\n"
        + "".join(f"I{i:04d},C{i % 30 + 1:03d},O{i % 60 + 1:04d},{i}.25\n" for i in range(1, 91)),
        encoding="utf-8",
    )
    return keyed


@pytest.mark.parametrize("kind", KINDS)
def test_three_sources_form_two_groups(three_tables: Path, kind: str) -> None:
    """M-C3 (a count fixed at 1 group and 2 columns) fails the summary assertion."""
    out = f"p.{kind}"
    result = _init("customers.csv", "orders.csv", "invoices.csv", "-o", out)
    assert result.exit_code == 0, _text(result)

    columns = columns_of(kind, (three_tables / out).read_text(encoding="utf-8"))
    spaces = {key: hashed_namespace(kind, entry) for key, (entry, _note) in columns.items()}
    assert [t for (t, c), ns in spaces.items() if c == "customer_id" and ns == "customer_id"] == [
        "customers",
        "orders",
        "invoices",
    ]
    assert sorted(t for (t, c), ns in spaces.items() if c == "order_id" and ns == "order_id") == [
        "invoices",
        "orders",
    ]
    assert "2 shared key group(s) (5 columns)" in _text(result)


# --- AT-C4 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_other_columns_equal_a_run_on_each_file_alone(keyed: Path, kind: str) -> None:
    both = _init("customers.csv", "orders.csv", "-o", f"p.{kind}")
    alone_c = _init("customers.csv", "-o", f"c.{kind}")
    alone_o = _init("orders.csv", "-o", f"o.{kind}")
    assert both.exit_code == alone_c.exit_code == alone_o.exit_code == 0

    together = columns_of(kind, (keyed / f"p.{kind}").read_text(encoding="utf-8"))
    solo_c = columns_of(kind, (keyed / f"c.{kind}").read_text(encoding="utf-8"))
    solo_o = columns_of(kind, (keyed / f"o.{kind}").read_text(encoding="utf-8"))
    for key, solo in (
        (("customers", "status"), solo_c),
        (("customers", "name"), solo_c),
        (("orders", "status"), solo_o),
        (("orders", "paid"), solo_o),
    ):
        assert together[key] == solo[key]
        assert hashed_namespace(kind, together[key][0]) is None


# --- AT-C5 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_two_spellings_of_one_key_share_a_namespace(key_work: Path, kind: str) -> None:
    (key_work / "customers.csv").write_text(
        "customer_id,name\n" + "".join(f"C{i:03d},name {i}\n" for i in range(1, 31)),
        encoding="utf-8",
    )
    (key_work / "accounts.csv").write_text(
        "CustomerID,balance\n" + "".join(f"C{i:03d},{i}.5\n" for i in range(1, 31)),
        encoding="utf-8",
    )
    result = _init("customers.csv", "accounts.csv", "-o", f"p.{kind}")
    assert result.exit_code == 0, _text(result)

    text = (key_work / f"p.{kind}").read_text(encoding="utf-8")
    columns = columns_of(kind, text)
    assert hashed_namespace(kind, columns[("customers", "customer_id")][0]) == "customer_id"
    assert hashed_namespace(kind, columns[("accounts", "CustomerID")][0]) == "customer_id"
    if kind == "decoy":
        assert "    customer_id : hash in customer_id ?" in text
        assert "    CustomerID : hash in customer_id ?" in text
    else:
        assert columns[("accounts", "CustomerID")][0] == {
            "name": "CustomerID",
            "strategy": "hash",
            "namespace": "customer_id",
        }


# --- AT-C6 -------------------------------------------------------------------------------------


def test_a_lone_file_keeps_the_golden_lines_and_prints_no_summary(
    key_work: Path, fake_models: FakeModels
) -> None:
    rows = ["email,dob,notes"]
    rows += [
        f"user{i}@example.invalid,19{70 + i % 30}-0{1 + i % 9}-1{i % 9},free text {i}"
        for i in range(200)
    ]
    (key_work / "people.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    result = _init("people.csv", "--detectors", "classifier,ner", "-o", "p.decoy", "--json")
    assert result.exit_code == 0, _text(result)
    assert json.loads(result.stdout)["link_candidate_count"] == 0

    got = columns_of("decoy", (key_work / "p.decoy").read_text(encoding="utf-8"))
    golden = columns_of("decoy", GOLDEN.read_text(encoding="utf-8"))
    for name in ("email", "dob", "notes"):
        assert got[("people", name)] == golden[("people", name)]
    plain = _init("people.csv", "--detectors", "classifier,ner", "-o", "q.decoy")
    assert SUMMARY not in _text(plain)


# --- AT-C10 ------------------------------------------------------------------------------------


def test_the_summary_line_counts_groups_and_columns(keyed: Path) -> None:
    """M-C10a prints the total of `suggestion_counts`; M-C10b adds an envelope key."""
    shown = _init("customers.csv", "orders.csv", "-o", "p.decoy")
    assert shown.exit_code == 0, _text(shown)
    line = (
        "1 shared key group(s) (2 columns) set to hash, one namespace per group. "
        "Check the note beside each suggested key."
    )
    assert " ".join(shown.output.split()).count(line) == 1, shown.output

    as_json = _init("customers.csv", "orders.csv", "-o", "q.decoy", "--json")
    assert as_json.exit_code == 0, _text(as_json)
    doc = json.loads(as_json.stdout)
    assert set(doc) == ENVELOPE_KEYS
    assert doc["link_candidate_count"] == 1
    assert SUMMARY not in as_json.stdout


def test_a_pipeline_member_has_the_two_extra_keys_only(keyed: Path) -> None:
    root = keyed / "acme"
    for folder in ("pipelines", "out"):
        (root / folder).mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["--project", str(root), "init", "customers.csv", "orders.csv", "--has-header", "--json"],
        input="",
    )
    assert result.exit_code == 0, _text(result)
    assert set(json.loads(result.stdout)) == ENVELOPE_KEYS | {"name", "project"}


# --- AT-C13 ------------------------------------------------------------------------------------


def test_headers_that_look_like_namespace_text_get_separate_namespaces(key_work: Path) -> None:
    names = ("decoy-set-namespace-customer_id", "key-decoy-set-namespace-customer_id")
    for file in ("a.csv", "b.csv"):
        (key_work / file).write_text(
            ",".join(names) + "\n" + "".join(f"C{i:03d},C{i:03d}\n" for i in range(1, 31)),
            encoding="utf-8",
        )
    pairs: dict[str, tuple[str | None, str | None]] = {}
    for kind in KINDS:
        result = _init("a.csv", "b.csv", "-o", f"p.{kind}")
        assert result.exit_code == 0, _text(result)

        path = key_work / f"p.{kind}"
        columns = columns_of(kind, path.read_text(encoding="utf-8"))
        spaces = {
            (table, name): hashed_namespace(kind, columns[(table, name)][0])
            for table in ("a", "b")
            for name in names
        }
        for name in names:
            assert spaces[("a", name)] == spaces[("b", name)] is not None
        assert spaces[("a", names[0])] != spaces[("a", names[1])]
        pairs[kind] = (spaces[("a", names[0])], spaces[("a", names[1])])

        path.write_text(clear_marks(path.read_text(encoding="utf-8")), encoding="utf-8")
        assert runner.invoke(app, ["validate", "config", path.name]).exit_code == 0
    assert pairs["decoy"] == pairs["yaml"]
