"""AT-1 and AT-2 of PERF-GUIDE: the seeded fixture writer. Small row counts only."""

from __future__ import annotations

import os
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from scripts.bench import fixtures as fx

ROWS = 3_000
GROUP = 1_000
LOCK = ".writer.lock"  # the per-root writer lock file, not fixture content


def _write(root: Path, rows: int = ROWS, **kw):
    return fx.write_fixture(root, ("customers", "orders"), rows, row_group_rows=GROUP, **kw)


def _sha(directory: Path) -> dict[str, str]:
    return {p.name: fx._sha256(p) for p in sorted(directory.glob("*.parquet"))}


def _snapshot(path: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()
    }


# --- AT-1 -----------------------------------------------------------------------------------


def test_same_seed_gives_same_bytes_and_another_seed_differs(tmp_path):
    a = _write(tmp_path / "a")
    b = _write(tmp_path / "b")
    assert _sha(a) == _sha(b)
    c = _write(tmp_path / "c", seed=fx.SEED + 1)
    assert _sha(c) != _sha(a)


def test_pins_are_in_fixture_json_and_verified(tmp_path):
    import json

    d = _write(tmp_path)
    record = json.loads((d / "fixture.json").read_text())
    assert record["pins"]["seed"] == fx.SEED
    assert record["pins"]["compression"] == "snappy"
    assert record["pins"]["row_group_rows"] == GROUP
    assert record["pins"]["pyarrow"] == pa.__version__
    assert set(record["files"]) == {"customers", "orders"}
    # a flipped byte is caught by the sha256 pin
    target = d / "customers.parquet"
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(bytes(data))
    with pytest.raises(fx.FixtureError, match="sha256"):
        _write(tmp_path)


def test_expected_sha_mismatch_refuses_before_rename(tmp_path):
    with pytest.raises(fx.FixtureError, match="differs from its pin"):
        _write(
            tmp_path, expected_sha256={"customers.parquet": "0" * 64, "orders.parquet": "0" * 64}
        )
    assert not [
        p for p in tmp_path.iterdir() if not p.name.startswith(".staging-") and p.name != LOCK
    ]


@pytest.mark.serial  # measures peak memory: other workers would skew it
def test_memory_stays_at_one_row_group(tmp_path, monkeypatch):
    def peak(rows: int) -> tuple[int, int]:
        sizes: list[int] = []
        alloc: list[int] = []
        real = fx._build_chunk

        def spy(*args, **kwargs):
            alloc.append(pa.total_allocated_bytes())  # before this chunk exists
            table = real(*args, **kwargs)
            sizes.append(table.num_rows)
            return table

        monkeypatch.setattr(fx, "_build_chunk", spy)
        _write(tmp_path / str(rows), rows)
        monkeypatch.setattr(fx, "_build_chunk", real)
        return max(sizes), max(alloc)

    small_rows, small_alloc = peak(3_000)
    large_rows, large_alloc = peak(30_000)
    assert small_rows == large_rows == GROUP
    assert large_alloc <= small_alloc + 2 * 1024 * 1024


def _fake_statvfs(free_bytes: int):
    real = os.statvfs

    def fake(path):
        stat = real(path)
        return os.statvfs_result(
            (stat.f_bsize, 1, stat.f_blocks, free_bytes, free_bytes, 0, 0, 0, 0, stat.f_namemax)
        )

    return fake


def test_disk_short_refuses_before_any_file_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "statvfs", _fake_statvfs(10))
    root = tmp_path / "fixtures"
    with pytest.raises(fx.DiskShort, match="short by"):
        _write(root)
    assert not root.exists()


def test_disk_need_is_summed_per_device(tmp_path, monkeypatch):
    # Two needs on one device pass alone and fail together.
    monkeypatch.setattr(os, "statvfs", _fake_statvfs(1000))
    one = fx.DiskNeed(tmp_path / "a", 600)
    fx.check_disk([one])
    with pytest.raises(fx.DiskShort):
        fx.check_disk([one, fx.DiskNeed(tmp_path / "b", 600)])


def test_interrupt_leaves_only_staging_and_retry_works(tmp_path):
    root = tmp_path / "fixtures"
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "attempt.json").write_text("{}")
    other = _write(root, 2_000)
    before = _snapshot(tmp_path)

    def interrupt(_staging):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _write(root, rows=ROWS, before_rename=interrupt)
    assert next(p.name for p in root.iterdir() if p.name not in (other.name, LOCK)).startswith(
        ".staging-"
    )
    assert len([p for p in root.iterdir() if p.name != LOCK]) == 2
    assert not (root / fx.fixture_name(("customers", "orders"), ROWS)).exists()
    assert {k for k in _snapshot(tmp_path) if ".staging-" not in k} == set(before)

    final = _write(root)
    assert final.is_dir()
    assert not list(root.glob(".staging-*"))
    after = _snapshot(tmp_path)
    assert all(after[k] == v for k, v in before.items())


def test_existing_fixture_is_returned_unchanged(tmp_path):
    d = _write(tmp_path)
    before = _snapshot(d)
    assert _write(tmp_path) == d
    assert _snapshot(d) == before


# --- AT-2 -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def shape(tmp_path_factory):
    rows = 20_000
    d = fx.write_fixture(
        tmp_path_factory.mktemp("shape"), ("customers", "orders"), rows, row_group_rows=5_000
    )
    return rows, pq.read_table(d / "customers.parquet"), pq.read_table(d / "orders.parquet")


def test_types_and_keys(shape):
    rows, customers, orders = shape
    assert customers.schema == fx.SCHEMAS["customers"]
    assert orders.schema == fx.SCHEMAS["orders"]
    ids = customers["customer_id"]
    assert pc.count_distinct(ids).as_py() == rows
    assert pc.min(ids).as_py() == 0 and pc.max(ids).as_py() == rows - 1
    assert pc.count_distinct(orders["order_id"]).as_py() == rows
    assert pc.all(pc.is_in(orders["customer_id"], value_set=ids.combine_chunks())).as_py()
    per_customer = pc.value_counts(orders["customer_id"]).field("counts")
    assert pc.max(per_customer).as_py() > 3  # some customers have many orders
    assert pc.count_distinct(orders["customer_id"]).as_py() < rows  # and some have none


def test_null_rates_within_one_point(shape):
    rows, customers, _ = shape
    for name in ("phone", "street"):
        assert abs(customers[name].null_count / rows - fx.NULL_RATE) < 0.01
    for name in set(customers.column_names) - {"phone", "street"}:
        assert customers[name].null_count == 0


def test_markers_unique_and_only_on_treated_columns(shape):
    _, customers, orders = shape
    for table, name in [(customers, c) for c in fx.MARKED["customers"]] + [(orders, "note")]:
        col = table[name].drop_null()
        assert pc.all(pc.starts_with(col, fx.MARKER)).as_py(), name
        assert pc.count_distinct(col).as_py() == len(col), name
    for table, names in (
        (customers, ["customer_id", "status", "birth_date", "balance"]),
        (orders, ["order_id", "customer_id", "channel", "amount", "order_date"]),
    ):
        for name in names:
            col = table[name]
            if pa.types.is_string(col.type):
                assert not pc.any(pc.match_substring(col, fx.MARKER)).as_py(), name


def test_email_is_whole_field_marker_address(shape):
    _, customers, _ = shape
    emails = customers["email"]
    assert emails.null_count == 0
    assert pc.all(pc.match_substring_regex(emails, r"^pgmark\d+@scan\.invalid$")).as_py()
    assert pc.count_distinct(emails).as_py() == len(emails)


def test_money_is_non_negative(shape):
    _, customers, orders = shape
    assert pc.min(customers["balance"]).as_py() >= 0
    assert pc.min(orders["amount"]).as_py() >= 0


def test_date_columns_use_many_distinct_days(shape):
    assert fx.DATE_SPAN_DAYS >= 20_000
    _, customers, orders = shape
    for col in (customers["birth_date"], orders["order_date"]):
        sample = col.slice(0, 10_000)
        assert pc.count_distinct(sample).as_py() >= 5_000
        days = pc.cast(col, pa.int32())
        assert pc.min(days).as_py() >= fx.DATE_BASE_DAY
        assert pc.max(days).as_py() < fx.DATE_BASE_DAY + fx.DATE_SPAN_DAYS


# --- reuse and concurrency (Codex round 1) --------------------------------------------------


def test_reuse_checks_the_callers_digest_pin(tmp_path):
    _write(tmp_path)
    with pytest.raises(fx.FixtureError, match="differs from its pin"):
        _write(
            tmp_path, expected_sha256={"customers.parquet": "0" * 64, "orders.parquet": "0" * 64}
        )


def test_reuse_does_not_trust_the_record_for_the_file_list(tmp_path):
    import json

    d = _write(tmp_path)
    record = json.loads((d / "fixture.json").read_text())
    record["files"] = {}
    (d / "fixture.json").write_text(json.dumps(record))
    (d / "customers.parquet").unlink()
    with pytest.raises(fx.FixtureError, match="does not match the request"):
        _write(tmp_path)


def test_a_small_fixture_moved_under_a_larger_name_is_refused(tmp_path):
    small = _write(tmp_path, 2_000)
    small.rename(tmp_path / fx.fixture_name(("customers", "orders"), ROWS))
    with pytest.raises(fx.FixtureError, match="does not match the request"):
        _write(tmp_path)


def test_reuse_still_checks_the_other_disk_needs(tmp_path):
    _write(tmp_path)
    with pytest.raises(fx.DiskShort):
        _write(tmp_path, needs=[fx.DiskNeed(tmp_path / "out", 10**20)])


def test_a_second_writer_does_not_delete_the_first_writers_staging(tmp_path):
    import threading

    started, release = threading.Event(), threading.Event()
    results: dict[str, object] = {}

    def first_hook(_staging):
        started.set()
        assert release.wait(30)

    def first():
        results["a"] = fx.write_fixture(
            tmp_path, ("orders",), 1_500, row_group_rows=GROUP, before_rename=first_hook
        )

    def second():
        results["b"] = fx.write_fixture(tmp_path, ("customers",), 1_500, row_group_rows=GROUP)

    t1 = threading.Thread(target=first)
    t1.start()
    assert started.wait(30)
    t2 = threading.Thread(target=second)
    t2.start()
    t2.join(1.0)
    assert t2.is_alive()  # the second writer waits on the root lock
    release.set()
    t1.join(30)
    t2.join(30)
    assert (tmp_path / fx.fixture_name(("orders",), 1_500)).is_dir()
    assert (tmp_path / fx.fixture_name(("customers",), 1_500)).is_dir()


def test_stale_staging_is_reclaimed_before_the_disk_check(tmp_path, monkeypatch):
    root = tmp_path / "fixtures"
    stale = root / ".staging-dead"
    stale.mkdir(parents=True)
    (stale / "big.bin").write_bytes(b"x" * 4096)
    seen: list[bool] = []
    real = fx.check_disk

    def spy(needs):
        seen.append(stale.exists())
        return real(needs)

    monkeypatch.setattr(fx, "check_disk", spy)
    _write(root)
    assert seen and not any(seen)


def test_reuse_reclaims_stale_staging_before_the_disk_check(tmp_path, monkeypatch):
    kept = _write(tmp_path / "fixtures", 2_000)
    stale = tmp_path / "fixtures" / ".staging-dead"
    stale.mkdir()
    (stale / "big.bin").write_bytes(b"x" * 4096)
    seen: list[bool] = []
    real = fx.check_disk

    def spy(needs):
        seen.append(stale.exists())
        return real(needs)

    monkeypatch.setattr(fx, "check_disk", spy)
    assert _write(tmp_path / "fixtures", 2_000) == kept
    assert seen == [False]
