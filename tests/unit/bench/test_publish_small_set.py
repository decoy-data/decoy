"""When the publisher calls a file published: the small set of jobs on both classes."""

from __future__ import annotations

import pytest
from scripts.bench import calibrate
from scripts.bench import publish as pub
from scripts.bench import scenarios as sc
from tests.unit.bench.publish_cases import (
    CAMPAIGN,
    make_manifest,
    put,
    put_required,
    required_cells,
    small_set_cells,
)
from tests.unit.bench.test_publish import M1, H, cell_of, edit, publish


def test_published_is_refused_when_a_job_of_the_set_is_not_measured(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    with pytest.raises(pub.Refused, match="small set"):
        publish(tmp_path, manifest, require_published=True)


def test_published_is_derived_from_the_small_set(tmp_path):
    cells = small_set_cells()
    manifest = make_manifest(tmp_path, cells)
    put_required(tmp_path, manifest)
    doc = publish(tmp_path, manifest, require_published=True)
    assert doc["status"] == "published"
    assert len(doc["cells"]) == 12
    assert sum(c["state"] == "measured" for c in doc["cells"]) == len(required_cells()) == 10
    first = required_cells()[0]
    edit(tmp_path, first, lambda d: d.update(state="timeout", reason="did not finish in 2 h"))
    assert publish(tmp_path, manifest)["status"] == "placeholder"


def test_the_100m_job_may_be_left_unrun_or_unfinished(tmp_path):
    cells = small_set_cells()
    large = [c for c in cells if c not in required_cells()]
    manifest = make_manifest(tmp_path, cells)
    put_required(tmp_path, manifest)
    doc = publish(tmp_path, manifest, require_published=True)
    reasons = [c["reason"] for c in doc["cells"] if c["state"] == "not_measured"]
    assert reasons == ["not run", "not run"]
    put(tmp_path, manifest, large[0], state="timeout", reason="did not finish in 2 h")
    doc = publish(tmp_path, manifest, require_published=True)
    assert [c["state"] for c in doc["cells"] if c["state"] != "measured"] == [
        "timeout",
        "not_measured",
    ]


@pytest.mark.parametrize("missing", [("MASK", "100M", "Small"), ("GENERATE", "10M", "Medium")])
def test_a_place_with_no_cell_is_not_published(tmp_path, missing):
    cells = [c for c in small_set_cells() if c[:3] != missing]
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        if cell in required_cells():
            put(tmp_path, manifest, cell)
    assert publish(tmp_path, manifest)["status"] == "placeholder"


@pytest.mark.parametrize("job", [("MASK", "100M"), ("MASK", "1M"), ("MASK-REPEAT", "1M")])
def test_a_place_listed_for_two_hosts_is_not_published(tmp_path, job):
    repeats = [("MASK-REPEAT", "1M", c, f"h-{c}") for c in sc.SMALL_SET_CLASSES]
    cells = [*small_set_cells(), *repeats, (*job, "Small", "h-second")]
    manifest = make_manifest(tmp_path, cells)
    put_required(tmp_path, manifest)
    with pytest.raises(pub.Refused, match="small set"):
        publish(tmp_path, manifest, require_published=True)


def test_a_calibration_record_beside_the_cells_is_not_a_stray_attempt(tmp_path):
    cell = ("SUBSET-MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    record = calibrate.record_path(tmp_path / "records", CAMPAIGN, M1, H)
    record.parent.mkdir(parents=True)
    record.write_text("{}")
    assert cell_of(publish(tmp_path, manifest), "SUBSET-MASK", M1)["state"] == "measured"


def test_the_set_needs_both_classes_and_no_laptop(tmp_path):
    cells = small_set_cells()
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        put(tmp_path, manifest, cell)
    doc = publish(tmp_path, manifest)
    assert pub.headline_holds(doc["cells"]) is True
    for cls in sc.SMALL_SET_CLASSES:
        without = [
            c
            for c in doc["cells"]
            if (c["scenario"], c["class"], c["rows_per_table"]) != ("GENERATE", cls, 10_000_000)
        ]
        assert pub.headline_holds(without) is False
