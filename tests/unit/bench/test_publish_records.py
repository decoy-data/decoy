"""PERF-GUIDE S3, orchestrator round 1: a recorded attempt must be exactly what the harness writes.

The publisher checks the whole record before it reduces anything: one warmup then five timed
runs, one observed route, the candidate's identity on every invocation, positive input bytes.
"""

from __future__ import annotations

import copy

import pytest
from scripts.bench import publish as pub
from scripts.bench import scenarios as sc
from tests.unit.bench.publish_cases import make_manifest, put
from tests.unit.bench.test_publish import M1, M10, H, cell_of, edit, one_cell, publish

SEQUENCE = "invocation sequence is not one warmup then 5 timed runs"
IDENTITY = "invocation identity differs from the candidate"


def test_a_route_field_outside_the_public_four_still_separates_routes(tmp_path):
    cell, manifest = one_cell(tmp_path)

    def mix(doc):
        runs = doc["invocations"][1:]
        for run in runs:
            run["route"] = {**run["route"], "sink": "used"}
        runs[1]["route"]["sink"] = "run.sink_unused.post_scan"

    edit(tmp_path, cell, mix)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "route changed between runs")


@pytest.mark.parametrize("field", ["cli_version", "engine_version"])
@pytest.mark.parametrize("which", [0, 3])  # the warmup and a timed run
def test_an_invocation_from_another_candidate_is_not_measured(tmp_path, field, which):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d["invocations"][which].update({field: "9.9.9"}))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", IDENTITY)


def test_a_provisional_attempt_has_no_candidate_to_match(tmp_path):
    cell, manifest = one_cell(tmp_path, provisional=True)
    edit(tmp_path, cell, lambda d: d["invocations"][3].update(cli_version="0.0.0-dev"))
    got = cell_of(publish(tmp_path, manifest, provisional=True), "MASK", M1)
    assert got["state"] == "measured"


def _swap_kinds(doc):
    first, second = doc["invocations"][:2]
    first["kind"], second["kind"] = second["kind"], first["kind"]


def _drop_warmup(doc):
    del doc["invocations"][0]


def _two_warmups(doc):
    extra = copy.deepcopy(doc["invocations"][0])
    extra["invocation_id"] = "warmup-extra"
    doc["invocations"].insert(0, extra)


def _warmup_last(doc):
    doc["invocations"].append(doc["invocations"].pop(0))


@pytest.mark.parametrize("change", [_swap_kinds, _drop_warmup, _two_warmups, _warmup_last])
def test_the_recorded_sequence_is_one_warmup_then_five_timed_runs(tmp_path, change):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, change)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", SEQUENCE)


def test_a_warmup_that_did_not_succeed_is_not_measured(tmp_path):
    cell, manifest = one_cell(tmp_path)
    edit(
        tmp_path,
        cell,
        lambda d: d["invocations"][0].update(state="not_measured", reason="runtime error"),
    )
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "runtime error"


def _headline_cells(extra=()):
    cells = [
        (s, z, c, f"h-{c}")
        for s in ("MASK", "GENERATE")
        for z in (M1, M10)
        for c in ("Large", "Medium", "Laptop")
    ]
    return [*cells, *extra]


def test_a_listed_headline_host_that_was_not_run_blocks_published(tmp_path):
    second = ("MASK", M1, "Large", "h-second")
    cells = _headline_cells([second])
    manifest = make_manifest(tmp_path, cells)
    for cell in cells[:-1]:
        put(tmp_path, manifest, cell)
    assert publish(tmp_path, manifest)["status"] == "placeholder"
    with pytest.raises(pub.Refused, match="headline"):
        publish(tmp_path, manifest, require_published=True)
    put(tmp_path, manifest, second)
    assert publish(tmp_path, manifest, require_published=True)["status"] == "published"


def test_a_manifest_with_no_cell_for_a_headline_coordinate_is_not_published(tmp_path):
    cells = _headline_cells()[1:]
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        put(tmp_path, manifest, cell)
    assert publish(tmp_path, manifest)["status"] == "placeholder"


def test_provisional_mode_still_checks_a_release_attempt_against_the_manifest(tmp_path):
    cells = [("MASK", M1, "Large", H), ("GENERATE", M1, "Large", H)]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0])
    edit(tmp_path, cells[0], lambda d: d["input"][0].update(sha256="9" * 64))
    got = cell_of(publish(tmp_path, manifest, provisional=True), "MASK", M1)
    assert got["reason"] == "fixture or pipeline differs from the manifest"


def test_a_provisional_attempt_is_not_held_to_the_manifest_digest(tmp_path):
    cell, manifest = one_cell(tmp_path, provisional=True)
    edit(tmp_path, cell, lambda d: d["input"][0].update(sha256="9" * 64))
    assert cell_of(publish(tmp_path, manifest, provisional=True), "MASK", M1)["state"] == "measured"


def test_a_physical_input_file_with_no_bytes_is_unusable(tmp_path):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d["input"][0].update(bytes=0))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "attempt record unusable"


def _dell_block(cls):
    def change(doc):
        doc["host"].update(
            machine_type="dell-5820-wsl2",
            mem_bytes=46_284_652_544,
            cgroup_unlimited=False,
            memory_limit_bytes=sc.CLASSES[cls].nominal_bytes,
            swap_max="0",
        )

    return change


def test_a_capped_dell_class_publishes_its_scope_limit_not_the_vm_memory(tmp_path):
    cells = [("MASK", M1, "Medium", H), ("MASK", M1, "Small", H)]
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        put(tmp_path, manifest, cell)
        edit(tmp_path, cell, _dell_block(cell[2]))
    shown = {c["id"]: c for c in publish(tmp_path, manifest)["classes"]}
    assert shown["Medium"]["observed_memory_bytes"] == 34_359_738_368
    assert shown["Small"]["observed_memory_bytes"] == 17_179_869_184
    for cls in ("Medium", "Small"):
        assert shown[cls]["machine_type"] == "dell-5820-wsl2"
        assert shown[cls]["how_applied"] == "cgroup limit"
