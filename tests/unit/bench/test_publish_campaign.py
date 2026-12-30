"""What the publisher refuses across a whole campaign: shared runs, other machines, lost evidence."""

from __future__ import annotations

import json

import pytest
from scripts.bench import publish as pub
from tests.unit.bench.publish_cases import (
    CAMPAIGN,
    COMMIT,
    ROUTE,
    make_manifest,
    put,
    write_json,
)
from tests.unit.bench.test_publish import M1, H, cell_of, edit, publish

SMALL, MEDIUM = ("MASK", M1, "Small", H), ("MASK", M1, "Medium", H)


def _two_classes(tmp_path):
    manifest = make_manifest(tmp_path, [SMALL, MEDIUM])
    return manifest, put(tmp_path, manifest, SMALL), put(tmp_path, manifest, MEDIUM)


def test_a_run_copied_to_another_cell_counts_in_neither(tmp_path):
    manifest, small, _ = _two_classes(tmp_path)
    edit(tmp_path, MEDIUM, lambda d: d.update(invocations=small["invocations"]))
    doc = publish(tmp_path, manifest)
    for cls in ("Small", "Medium"):
        got = cell_of(doc, "MASK", M1, cls)
        assert (got["state"], got["reason"]) == ("not_measured", pub.SHARED_ID)
        assert "timed_ns" not in got


def test_one_shared_warmup_id_is_enough(tmp_path):
    manifest, small, _ = _two_classes(tmp_path)
    shared = small["invocations"][0]["invocation_id"]
    edit(tmp_path, MEDIUM, lambda d: d["invocations"][0].update(invocation_id=shared))
    assert {c["reason"] for c in publish(tmp_path, manifest)["cells"]} == {pub.SHARED_ID}


@pytest.mark.parametrize("state", ["mixed", "native", "arrow", "python", None])
def test_every_route_word_of_the_engine_is_accepted(tmp_path, state):
    manifest = make_manifest(tmp_path, [MEDIUM])
    route = {**ROUTE, "execution_mode": "chunked", "native": {"applicable": True, "state": state}}
    put(tmp_path, manifest, MEDIUM)
    edit(tmp_path, MEDIUM, lambda d: [r.update(route=route) for r in d["invocations"]])
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert got["state"] == "measured" and got["route"]["native"]["state"] == state


@pytest.mark.parametrize(
    "change",
    [
        {"cpus": 4},
        {"memory_limit_bytes": 17_179_869_184},
        {"memory_limit_bytes": None},
        {"swap_max": "max"},
        {"swap_max": None},
        {"platform": "darwin"},
        None,
    ],
)
def test_a_record_that_does_not_show_its_class_is_not_measured(tmp_path, change):
    manifest = make_manifest(tmp_path, [MEDIUM])
    put(tmp_path, manifest, MEDIUM)
    edit(tmp_path, MEDIUM, lambda d: d["host"].update(change) if change else d.pop("host"))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", pub.NOT_THE_CLASS)


def _command(tmp_path, out):
    return [
        "--campaign", str(tmp_path / "manifest.json"), "--records", str(tmp_path / "records"),
        "--evidence-commit", COMMIT, "--out", str(out),
    ]  # fmt: skip


def test_out_never_replaces_the_manifest_or_a_record(tmp_path):
    manifest = make_manifest(tmp_path, [MEDIUM])
    put(tmp_path, manifest, MEDIUM)
    cell = tmp_path / "records" / CAMPAIGN / "MASK" / M1 / "Medium" / H
    calibration = tmp_path / "records" / CAMPAIGN / "calibration" / "calibration.json"
    calibration.parent.mkdir()
    write_json(calibration, {})
    (tmp_path / "link").symlink_to(cell, target_is_directory=True)
    guarded = [
        tmp_path / "manifest.json", cell / "attempt.json", cell / "started.json", calibration,
        tmp_path / "link" / "attempt.json",
    ]  # fmt: skip
    for out in guarded:
        before = out.read_bytes()
        assert pub.main(_command(tmp_path, out)) == 1, out
        assert out.read_bytes() == before, out
    beside = tmp_path / "records" / CAMPAIGN / "performance.json"
    assert pub.main(_command(tmp_path, beside)) == 0
    assert json.loads(beside.read_text())["evidence"]["campaign"] == CAMPAIGN
