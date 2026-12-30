"""The campaign manifest writer: the small set, real fixture digests and the run commands."""

from __future__ import annotations

import hashlib
import json
import shlex

import pytest
from scripts.bench import calibrate, manifest
from scripts.bench import fixtures as fx
from scripts.bench import run as bench_run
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


def _calibrated(tmp_path, size="10M", **changes):
    record = calibrate.record_path(tmp_path / "records", "c1", size, HOST)
    record.parent.mkdir(parents=True)
    doc = {"schema": 1, "size": size, "rows": sc.SIZES[size], "digest": REFERENCE, **changes}
    write_json(record, doc)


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
    jobs = [*sc.SMALL_SET, (sc.REPEAT_SCENARIO, sc.REPEAT_SIZE)]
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


def test_the_optional_job_can_be_left_out_with_its_data(tmp_path, capsys):
    _calibrated(tmp_path)
    assert manifest.main([*_args(tmp_path), "--skip-optional"]) == 0
    doc = json.loads((tmp_path / "m.json").read_text())
    assert sum(c["size"] == "100M" for c in doc["cells"]) == 2  # published as not run
    assert set(doc["fixture_sha256"]) == {"1M", "10M"}
    assert not list((tmp_path / "fixtures").glob("*-1000-*"))  # no 100M data at this scale
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 12 and not any("100M" in line for line in lines)


@pytest.mark.parametrize(
    "changes", [{"size": "1M"}, {"rows": 1_000_000}, {"schema": 2}, {"digest": "x" * 64}]
)
def test_a_calibration_record_of_another_size_is_not_used(tmp_path, changes):
    _calibrated(tmp_path, **changes)
    assert manifest.main(_args(tmp_path)) == 1
    assert not (tmp_path / "m.json").exists()


def _words(command):
    words = shlex.split(command)
    return words, {w: words[i + 1] for i, w in enumerate(words[:-1]) if w.startswith("--")}


def test_the_commands_carry_the_chosen_folders_quoted(tmp_path, capsys):
    root = tmp_path / "a folder's name"
    root.mkdir()
    args = [*_args(root), "--dist", str(root / "dist"), "--pubkey", str(root / "key.pem")]
    assert manifest.main(args) == 1  # no record yet: the calibrate command is printed
    words, options = _words(capsys.readouterr().err.strip().splitlines()[-1])
    assert words[:5] == ["systemd-run", "--user", "--scope", "-p", "MemoryMax=16G"]
    assert words[words.index("taskset") + 2] == "0-3"
    assert options["--records"] == str(root / "records")
    assert options["--fixtures"] == str(root / "fixtures")
    calibrate.build_parser().parse_args(words[words.index("scripts.bench.calibrate") + 1 :])
    _calibrated(root)
    assert manifest.main(args) == 0
    for line in capsys.readouterr().out.splitlines():
        words, options = _words(line)
        assert options["--records"] == str(root / "records")
        assert options["--fixtures"] == str(root / "fixtures")
        assert options["--manifest"] == str(root / "m.json")
        assert options["--dist"] == str(root / "dist")
        bench_run.build_parser().parse_args(words[words.index("scripts.bench.run") + 1 :])


def test_the_manifest_schedules_the_repeat_the_publisher_compares():
    last = manifest.cells_in_run_order()[-len(sc.SMALL_SET_CLASSES) :]
    assert {(s, z) for s, z, _ in last} == {(sc.REPEAT_SCENARIO, sc.REPEAT_SIZE)}
    assert (sc.REPEAT_BASE, sc.REPEAT_SIZE) in sc.SMALL_SET
    assert sc.SCENARIOS[sc.REPEAT_SCENARIO].body == sc.SCENARIOS[sc.REPEAT_BASE].body
