"""The campaign manifest writer: the small set, real fixture digests and the run commands."""

from __future__ import annotations

import hashlib
import json

import pytest
from scripts.bench import calibrate, manifest
from scripts.bench import fixtures as fx
from scripts.bench import scenarios as sc
from tests.unit.bench.publish_cases import RECORD, write_json

HOST = "box"
REFERENCE = "ab" * 32


@pytest.fixture(autouse=True)
def tiny_fixtures(monkeypatch):
    """The real writer at one hundred thousandth of the rows: 1M becomes 10."""
    real = fx.write_fixture

    def small(root, tables, rows):
        return real(root, tables, rows // 100_000, row_group_rows=fx.ROW_GROUP_ROWS)

    monkeypatch.setattr(fx, "write_fixture", small)


def _calibrated(tmp_path, size="10M"):
    record = calibrate.record_path(tmp_path / "records", "c1", size, HOST)
    record.parent.mkdir(parents=True)
    write_json(record, {"digest": REFERENCE})


def _args(tmp_path):
    candidate = write_json(tmp_path / "candidate.json", RECORD)
    return [
        "--campaign", "c1", "--candidate", str(candidate), "--out", str(tmp_path / "m.json"),
        "--host", HOST, "--records", str(tmp_path / "records"),
        "--fixtures", str(tmp_path / "fixtures"),
    ]  # fmt: skip


def test_the_manifest_lists_the_small_set_and_the_fixture_digests(tmp_path):
    _calibrated(tmp_path)
    assert manifest.main(_args(tmp_path)) == 0
    doc = json.loads((tmp_path / "m.json").read_text())
    cells = {(c["scenario"], c["size"], c["class"], c["host"]) for c in doc["cells"]}
    jobs = [*sc.SMALL_SET, manifest.REPEAT]
    assert cells == {(s, z, c, HOST) for s, z in jobs for c in sc.SMALL_SET_CLASSES}
    assert doc["subset_references"] == {"10M": REFERENCE}
    assert set(doc["fixture_sha256"]) == {"1M", "10M", "100M"}
    (orders,) = (tmp_path / "fixtures").glob("customers+orders-*/orders.parquet")
    digest = hashlib.sha256(orders.read_bytes()).hexdigest()
    assert doc["fixture_sha256"]["10M"]["orders.parquet"] == digest


def test_the_commands_cap_cpus_with_taskset_and_end_with_the_repeat(tmp_path, capsys):
    _calibrated(tmp_path)
    assert manifest.main(_args(tmp_path)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 14
    assert "MemoryMax=16G -p MemorySwapMax=0 taskset -c 0-3 " in lines[0]
    assert all("AllowedCPUs" not in line for line in lines)
    assert [line.split("--cell ")[1] for line in lines[-4:]] == [
        "MASK/100M --class Small",
        "MASK/100M --class Medium",
        "MASK-REPEAT/1M --class Small",
        "MASK-REPEAT/1M --class Medium",
    ]
    assert any("taskset -c 0-7 " in line and "MemoryMax=32G" in line for line in lines)


def test_a_missing_calibration_record_refuses_before_any_fixture(tmp_path, capsys):
    assert manifest.main(_args(tmp_path)) == 1
    assert "scripts.bench.calibrate" in capsys.readouterr().err
    assert not (tmp_path / "m.json").exists()
    assert not (tmp_path / "fixtures").exists()


def test_an_existing_manifest_is_never_replaced(tmp_path):
    _calibrated(tmp_path)
    (tmp_path / "m.json").write_text("{}")
    assert manifest.main(_args(tmp_path)) == 1
    assert (tmp_path / "m.json").read_text() == "{}"
