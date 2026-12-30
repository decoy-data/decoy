"""AT-3 of PERF-GUIDE: the frozen scenarios, on the installed dev CLI with a 1k fixture.

The first half pins constants (a change is a new benchmark). The second half runs every scenario
through `decoy run` and compares the delivered output with the frozen values, bucket labels
included (B7, S3b step 0: no pipeline is edited to dodge `bucketize`).
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from scripts.bench import fixtures as fx
from scripts.bench import scenarios as sc

ROWS = sc.SUBSET_1K_ROWS
KEY_HEX = "ab" * sc.KEY_BYTES

# --- frozen constants -----------------------------------------------------------------------


def test_constants_are_frozen():
    assert sc.SEED == fx.SEED == 20261124
    assert sc.KEY_ENV == "DECOY_BENCH_MASK_KEY"
    assert sc.SIZES == {"1k": 1_000, "1M": 1_000_000, "10M": 10_000_000, "100M": 100_000_000}
    assert (sc.TIMED_RUNS, sc.TIMEOUT_SECONDS, sc.HIGH_VARIANCE_RATIO) == (5, 7200, 1.5)
    assert sc.REDACT_REPLACEMENT == "REDACTED"
    assert (sc.BUCKET_WIDTH, sc.BUCKET_FORMAT) == (100, "lower")
    assert (sc.DATE_SHIFT_MIN_DAYS, sc.DATE_SHIFT_MAX_DAYS) == (-30, 30)


def test_class_table_is_frozen():
    table = {c.name: (c.cpus, c.nominal_bytes, c.label, c.host) for c in sc.CLASSES.values()}
    assert table == {
        "Small": (
            4,
            17179869184,
            "16 GiB",
            "Dell 5820 i9-10940X, WSL2, user scope 4 CPUs 16 GiB, swap 0",
        ),
        "Medium": (
            8,
            34359738368,
            "32 GiB",
            "Dell 5820 i9-10940X, WSL2, user scope 8 CPUs 32 GiB, swap 0",
        ),
        "Laptop": (10, None, "16 GB", "Mac mini M4 (4P+6E)"),  # bytes pinned by S2b
    }


def test_scenario_table_is_frozen():
    shape = {s.id: (s.sizes, s.tables, s.delivered, s.mode) for s in sc.SCENARIOS.values()}
    big = ("1M", "10M", "100M")
    assert shape == {
        "MASK": (big, ("customers",), ("customers",), "mask"),
        "MASK-SCAN": (big, ("customers",), ("customers",), "mask"),
        "SUBSET-MASK": (big, ("customers", "orders"), ("customers", "orders"), "mask"),
        "GENERATE": (big, (), ("customers",), "generate"),
        "MASK-REPEAT": (("1M",), ("customers",), ("customers",), "mask"),
    }
    assert set(sc.REQUIRED_CHECKS) == set(sc.SCENARIOS)
    assert sc.REQUIRED_CHECKS["SUBSET-MASK"] == (
        "result_doc",
        "subset_rows",
        "schema",
        "marker_scan",
        "key_join",
        "column_predicates",
        "pair_set",
    )
    assert sc.REQUIRED_CHECKS["MASK-SCAN"] == (*sc.REQUIRED_CHECKS["MASK"], "pre_scan")
    assert sc.REQUIRED_CHECKS["GENERATE"] == ("result_doc", "rows", "schema", "generate_domains")


def test_pipeline_text_is_pinned_by_digest():
    assert {k: sc.pipeline_sha256(k) for k in sc.SCENARIOS} == {
        "MASK": "f9bb75c8fa26a293b2e0472b50c9c3976d533feb7b7e1d4701de4c68a5fb98b3",
        "MASK-SCAN": "991c5ba6f52a57fe873db26d88f81ce944f0d333e65cb60b88aba67533ed6bb9",
        "SUBSET-MASK": "55f3dcf5f6aff7477f91ac05fa5af205953a75e0bb69c8dd2f62cf6f3b96714a",
        "GENERATE": "6033de127207c70eff537a1528121e7fa78e4cdf89746542f9cf6fe6d843a8b5",
        "MASK-REPEAT": "f9bb75c8fa26a293b2e0472b50c9c3976d533feb7b7e1d4701de4c68a5fb98b3",
    }


def test_pipelines_say_what_the_constants_say():
    """The text and the treatment tables are one fact written twice; they must agree."""
    body = sc.SCENARIOS["SUBSET-MASK"].body
    fakers = dict(re.findall(r"(\w+) +: faker\((\w+)\)", body))
    assert {k: v for k, v in fakers.items() if k in sc.FAKER_PROVIDERS} == sc.FAKER_PROVIDERS
    assert set(fakers) == set(sc.FAKER_PROVIDERS)
    redacted = set(re.findall(r"(\w+) +: redact", body))
    assert redacted == {c for cols in sc.REDACT_COLUMNS.values() for c in cols}
    shifted = re.findall(r"(\w+) +: date_shift\(min_days: (-?\d+), max_days: (-?\d+), ", body)
    assert {c for c, _, _ in shifted} == set(sc.DATE_SHIFT_COLUMNS)
    assert {(a, b) for _, a, b in shifted} == {
        (str(sc.DATE_SHIFT_MIN_DAYS), str(sc.DATE_SHIFT_MAX_DAYS))
    }
    buckets = re.findall(r"(\w+) +: bucketize\(width: (\d+), format: (\w+)\)", body)
    assert {c for c, _, _ in buckets} == set(sc.BUCKET_COLUMNS)
    assert {(w, f) for _, w, f in buckets} == {(str(sc.BUCKET_WIDTH), sc.BUCKET_FORMAT)}
    assert f'seed {sc.SEED}\n  secret ref("env:{sc.KEY_ENV}")' in body
    assert "start customers sample 10% by customer_id" in body
    assert "follow customers.customer_id -> orders.customer_id downward" in body
    assert "\n    allow dangling\n  }\n" in body
    assert "scan before(regex)" in sc.SCENARIOS["MASK-SCAN"].body
    assert "scan before" not in sc.SCENARIOS["MASK"].body


def test_every_column_has_one_treatment():
    for table, schema in fx.SCHEMAS.items():
        names = set(schema.names)
        treated = (
            {c for c, t in sc.BUCKET_COLUMNS.items() if t == table}
            | {c for c, t in sc.DATE_SHIFT_COLUMNS.items() if t == table}
            | set(sc.REDACT_COLUMNS.get(table, ()))
            | set(sc.PASSTHROUGH_COLUMNS[table])
            | (set(sc.FAKER_PROVIDERS) if table == "customers" else set())
        )
        assert treated == names


def test_column_strategies_cover_every_column_once():
    for table, schema in fx.SCHEMAS.items():
        strategies = sc.column_strategies(table)
        assert set(strategies) == set(schema.names)
        assert set(strategies.values()) <= set(sc.NULL_RULE)
    assert sc.column_strategies("orders")["amount"] == "bucketize"


def test_delivered_schema_names_follow_the_fixture():
    for sid, tables in sc.DELIVERED_SCHEMA.items():
        assert tuple(tables) == sc.SCENARIOS[sid].delivered
        for table, columns in tables.items():
            assert [n for n, _ in columns] == fx.SCHEMAS[table].names


def test_render_pipeline_fills_slots_and_refuses_odd_paths(tmp_path):
    text = sc.render_pipeline("GENERATE", src=tmp_path, out=tmp_path / "o", rows=42)
    assert "rows 42 " in text and "@" not in text
    assert f'to parquet("{tmp_path / "o"}/customers.parquet")' in text
    for bad in ('a"b', "a\\b", "a\nb"):
        with pytest.raises(ValueError):
            sc.render_pipeline("MASK", src=Path(bad), out=tmp_path, rows=1)


def test_render_pipeline_keeps_tokens_inside_paths(tmp_path):
    src = tmp_path / "@OUT@" / "a@b"
    out = tmp_path / "o"
    text = sc.render_pipeline("MASK", src=src, out=out, rows=7)
    assert f'to parquet("{out}/customers.parquet")' in text
    assert str(src) in text
    assert text.count("@OUT@") == text.count(str(tmp_path / "@OUT@"))


def test_bucket_label_is_the_integer_lower_bound():
    assert [sc.bucket_label(v) for v in (0.0, 99.99, 100.0, 1200.0, 1299.5, 2588.6)] == [
        "0",
        "0",
        "100",
        "1200",
        "1200",
        "2500",
    ]


def test_subset_digest_definition():
    ids = [5, 1, 9]
    text = ",".join(str(n) for n in (3, 1, 9, 15, (25 + 1 + 81) % sc.SUBSET_P))
    import hashlib

    assert sc.subset_digest(ids) == hashlib.sha256(text.encode()).hexdigest()
    assert sc.subset_digest(reversed(ids)) == sc.subset_digest(ids)
    assert sc.subset_digest([5, 1, 10]) != sc.subset_digest(ids)  # a swapped member shows
    big = 2**62
    assert sc.subset_digest([big, big + 1])  # exact integers, no float
    with pytest.raises(ValueError):
        sc.subset_digest([])


@pytest.mark.serial  # reads the free disk of the host through the budget helpers
def test_subset_parent_count_and_denominators():
    assert [sc.subset_parent_count(n) for n in (1, 5, 1_000, 1_000_000)] == [1, 1, 100, 100_000]
    assert sc.denominator_rows("MASK", 1_000_000) == 1_000_000
    assert sc.denominator_rows("SUBSET-MASK", 1_000_000) == 2_000_000
    assert sc.denominator_rows("GENERATE", 1_000_000) == 1_000_000
    small, big = sc.disk_budget("SUBSET-MASK", 1_000_000), sc.disk_budget("SUBSET-MASK", 10_000_000)
    assert big["fixture"] == 10 * small["fixture"] and big["output"] == 10 * small["output"]
    assert sc.disk_budget("GENERATE", 1_000_000)["fixture"] == 0
    # The checks' DuckDB spill folder gets at least the size of one delivered output.
    assert small["check_temp"] >= small["output"] and big["check_temp"] == 10 * small["check_temp"]
    assert sc.disk_budget("GENERATE", 1_000_000)["check_temp"] > 0


# --- the installed dev CLI ------------------------------------------------------------------


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    return fx.write_fixture(
        tmp_path_factory.mktemp("fx"), ("customers", "orders"), ROWS, row_group_rows=ROWS
    )


def _run(sid, tmp, fixture_dir, transform=lambda text: text, *, key=KEY_HEX):
    """Run one scenario through `decoy run`; return (process, result document or None, out dir)."""
    out = tmp / "out"
    out.mkdir()
    home = tmp / "home"
    home.mkdir()
    pipeline = tmp / "pipeline.decoy"
    pipeline.write_text(transform(sc.render_pipeline(sid, src=fixture_dir, out=out, rows=ROWS)))
    return _invoke(sid, tmp, pipeline, out, home, key)


def _invoke(sid, tmp, pipeline, out, home, key):
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    if key is not None:
        env[sc.KEY_ENV] = key
    result = tmp / "result.json"
    cmd = [sys.executable, "-m", "decoy", "--no-update-check", "run", "--no-native", str(pipeline)]
    cmd += ["--json", "--result", str(result)]
    if sc.SCENARIOS[sid].mode == "generate":
        cmd += ["--mode", "generate"]
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=tmp, timeout=300)
    doc = json.loads(result.read_text()) if result.exists() else None
    return done, doc, out


def _rows_by_id(path: Path, key: str) -> dict[int, dict]:
    return {row[key]: row for row in pq.read_table(path).to_pylist()}


def _schema(path: Path) -> list[tuple[str, str]]:
    schema = pq.read_schema(path)
    return [(n, str(t)) for n, t in zip(schema.names, schema.types, strict=True)]


def _expected_schema(sid: str, table: str) -> list[tuple[str, str]]:
    return list(sc.DELIVERED_SCHEMA[sid][table])


def _labels_match(delivered: Path, source: Path, key: str, column: str) -> None:
    """Every delivered bucket label is the exact `floor(v / 100) * 100` text of its source value."""
    src = _rows_by_id(source, key)
    got = _rows_by_id(delivered, key)
    assert got
    for k, row in got.items():
        value = src[k][column]
        expected = None if value is None else sc.bucket_label(value)
        assert row[column] == expected


def test_strategies_and_providers_exist_in_the_installed_engine():
    import decoy_engine
    from decoy_engine.providers_v2 import ProviderError, get_default_registry

    catalog = {info.name for info in decoy_engine.strategy_catalog()}
    assert set(sc.STRATEGIES) <= catalog
    registry = get_default_registry()
    for provider in sc.FAKER_PROVIDERS.values():
        assert registry.get_capabilities(provider).provider == provider
    generate = set(decoy_engine.list_generate_faker_providers())
    assert set(sc.GENERATE_PROVIDERS.values()) <= generate
    # A generate-only name is not a masking provider.
    assert "postcode" in generate
    with pytest.raises(ProviderError):
        registry.get_capabilities("postcode")


@pytest.mark.parametrize("sid", ["MASK", "MASK-SCAN", "MASK-REPEAT"])
def test_mask_scenarios_deliver_the_frozen_output(sid, tmp_path, fixture_dir):
    done, doc, out = _run(sid, tmp_path, fixture_dir)
    assert done.returncode == 0, done.stderr[-400:]
    assert doc["exit_code"] == 0
    (table,) = doc["tables"]
    assert table["delivery"]["state"] == "delivered"
    assert table["delivery"]["output"] == "customers.parquet"
    delivered = out / "customers.parquet"
    assert _schema(delivered) == _expected_schema(sid, "customers")
    source = _rows_by_id(fixture_dir / "customers.parquet", "customer_id")
    got = _rows_by_id(delivered, "customer_id")
    assert got.keys() == source.keys()
    emails = set()
    for key, row in got.items():
        src = source[key]
        for column in ("ssn", "street"):
            expected = None if src[column] is None else sc.REDACT_REPLACEMENT
            assert row[column] == expected
        for column in ("first_name", "last_name", "email", "phone", "city", "postcode"):
            assert (row[column] is None) == (src[column] is None)
            assert row[column] is None or "pgmark" not in row[column]
        assert row["status"] == src["status"]
        shift = (row["birth_date"] - src["birth_date"]).days
        assert sc.DATE_SHIFT_MIN_DAYS <= shift <= sc.DATE_SHIFT_MAX_DAYS
        emails.add(row["email"])
    assert len(emails - {None}) >= 2
    changed = sum(got[k]["birth_date"] != source[k]["birth_date"] for k in got)
    assert changed >= 0.9 * ROWS
    _labels_match(delivered, fixture_dir / "customers.parquet", "customer_id", "balance")


def test_subset_mask_keeps_the_frozen_parent_set(tmp_path, fixture_dir):
    done, doc, out = _run("SUBSET-MASK", tmp_path, fixture_dir)
    assert done.returncode == 0, done.stderr[-400:]
    assert [t["delivery"]["output"] for t in doc["tables"]] == [
        "customers.parquet",
        "orders.parquet",
    ]
    assert _schema(out / "customers.parquet") == _expected_schema("SUBSET-MASK", "customers")
    assert _schema(out / "orders.parquet") == _expected_schema("SUBSET-MASK", "orders")
    parents = [r["customer_id"] for r in pq.read_table(out / "customers.parquet").to_pylist()]
    assert len(parents) == len(set(parents)) == sc.subset_parent_count(ROWS)
    assert sc.subset_digest(parents) == sc.SUBSET_1K_DIGEST
    source = {
        r["customer_id"] for r in pq.read_table(fixture_dir / "customers.parquet").to_pylist()
    }
    assert set(parents) <= source
    src_orders = pq.read_table(fixture_dir / "orders.parquet").to_pylist()
    expected = {
        (o["order_id"], o["customer_id"]) for o in src_orders if o["customer_id"] in set(parents)
    }
    delivered = pq.read_table(out / "orders.parquet").to_pylist()
    pairs = [(o["order_id"], o["customer_id"]) for o in delivered]
    assert len(pairs) == len(set(pairs))
    assert set(pairs) == expected
    assert {o["note"] for o in delivered} == {sc.REDACT_REPLACEMENT}
    _labels_match(
        out / "customers.parquet", fixture_dir / "customers.parquet", "customer_id", "balance"
    )
    _labels_match(out / "orders.parquet", fixture_dir / "orders.parquet", "order_id", "amount")


def test_generate_delivers_the_frozen_schema(tmp_path, fixture_dir):
    done, doc, out = _run("GENERATE", tmp_path, fixture_dir)
    assert done.returncode == 0, done.stderr[-400:]
    (table,) = doc["tables"]
    assert table["delivery"]["state"] == "delivered"
    delivered = out / "customers.parquet"
    assert _schema(delivered) == list(sc.DELIVERED_SCHEMA["GENERATE"]["customers"])
    rows = pq.read_table(delivered).to_pylist()
    assert len(rows) == ROWS
    assert len({r["customer_id"] for r in rows}) == ROWS
    assert {r["status"] for r in rows} <= {"active", "closed", "pending", "suspended", "trial"}
    for column in rows[0]:
        assert any(r[column] is not None for r in rows)
    assert all(math.isfinite(r["balance"]) for r in rows)


def test_missing_key_stops_the_run(tmp_path, fixture_dir):
    done, doc, out = _run("MASK", tmp_path, fixture_dir, key=None)
    assert done.returncode != 0
    assert doc is not None and doc["failure"]["reason"]["code"] == "missing_mask_secret"
    assert not (out / "customers.parquet").exists()


def test_mask_scan_reports_the_pre_scan_check(tmp_path, fixture_dir):
    done, doc, _ = _run("MASK-SCAN", tmp_path, fixture_dir)
    assert done.returncode == 0, done.stderr[-400:]
    checks = {c["id"]: c for c in doc["checks"]}
    assert sc.PRE_SCAN_CHECK_ID in checks
    assert sc.PRE_SCAN_PASSED_COUNT is not None
    check = checks[sc.PRE_SCAN_CHECK_ID]
    assert check["status"] == "passed"
    assert check["counts"]["pass"] == sc.PRE_SCAN_PASSED_COUNT > 0


def test_mask_scan_passes_when_customer_ids_look_like_record_numbers(tmp_path, fixture_dir):
    """A large fixture has six-digit ids, which the scan reads as medical record numbers."""
    src = tmp_path / "src"
    src.mkdir()
    table = pq.read_table(fixture_dir / "customers.parquet")
    at = table.schema.get_field_index("customer_id")
    ids = pa.array([n + 900_000 for n in table["customer_id"].to_pylist()], pa.int64())
    pq.write_table(table.set_column(at, table.schema.field(at), ids), src / "customers.parquet")
    done, doc, _ = _run("MASK-SCAN", tmp_path, src)
    assert done.returncode == 0, done.stderr[-400:]
    assert [c["id"] for c in doc["checks"]] == [sc.PRE_SCAN_CHECK_ID]  # no run after the masking
    (check,) = doc["checks"]
    assert check["status"] == "passed"  # what the `pre_scan` guard reads, with the count
    flagged = sc.pre_scan_passed_count(sc.SIZES["1M"])
    assert check["counts"] == {"pass": flagged, "warning": 0, "fail": 0, "error": 0}
    assert (sc.pre_scan_passed_count(ROWS), flagged) == (2, 3)


def _email_passthrough(text: str) -> str:
    return text.replace("    email      : faker(person_email)\n", "    keep email\n")


def test_mask_scan_warns_when_email_is_left_unmasked(tmp_path, fixture_dir):
    done, doc, _ = _run("MASK-SCAN", tmp_path, fixture_dir, _email_passthrough)
    assert done.returncode == 0, done.stderr[-400:]
    check = {c["id"]: c for c in doc["checks"]}[sc.PRE_SCAN_CHECK_ID]
    assert check["status"] == "warned"


def test_the_generate_strategy_names_are_the_ones_the_pipeline_uses():
    body = sc.SCENARIOS["GENERATE"].body
    for name in sc.GENERATE_STRATEGIES:
        assert f"{name}(" in body
    assert set(re.findall(r"= (\w+)\(", body)) == set(sc.GENERATE_STRATEGIES)
