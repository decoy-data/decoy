"""AT-11 and AT-12 of PERF-GUIDE (S3): the publisher's qualification, refusals and output.

Attempts are written the way `_attempt.run_attempt` writes them (see `publish_cases`), under a real
campaign manifest. Everything else is the real publisher: nothing in it is mocked.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.bench import _release as rel
from scripts.bench import _supervise
from scripts.bench import publish as pub
from scripts.bench import scenarios as sc
from tests.unit.bench.publish_cases import (
    CAMPAIGN,
    COMMIT,
    PLAIN_WALLS,
    ROUTE,
    attempt_doc,
    make_manifest,
    put,
    write_attempt,
    write_json,
)  # fmt: skip

GOLDEN = Path(__file__).parent / "golden" / "publish.json"
M1, M10 = "1M", "10M"
H = "h1"
CAPACITY = sorted(_supervise.default_capacity_codes())[0]


def cell_of(doc: dict, scenario: str, size: str, cls: str = "Medium", host: str = H) -> dict:
    (found,) = [
        c
        for c in doc["cells"]
        if (c["scenario"], c["rows_per_table"], c["class"], c["host"])
        == (scenario, sc.SIZES[size], cls, host)
    ]
    return found


def publish(tmp: Path, manifest, **kw) -> dict:
    return pub.publish(manifest, tmp / "records", commit=COMMIT, **kw)


def edit(tmp: Path, cell, change) -> None:
    """Rewrite one written attempt through `change(doc)`."""
    scenario, size, cls, host = cell
    path = tmp / "records" / CAMPAIGN / scenario / size / cls / host / "attempt.json"
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc))


# --- AT-11: qualification ---------------------------------------------------------------------


def test_a_campaign_publishes_every_state_with_its_reason(tmp_path):
    cells = [
        ("MASK", M1, "Medium", H),
        ("GENERATE", M1, "Medium", H),
        ("SUBSET-MASK", M1, "Medium", H),
        ("MASK-SCAN", M1, "Medium", H),
        ("MASK", M10, "Medium", H),
        ("MASK", "100M", "Medium", H),
        ("GENERATE", M10, "Medium", H),
    ]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0])
    put(tmp_path, manifest, cells[1])
    put(tmp_path, manifest, cells[2], state="refused", reason=CAPACITY)
    put(tmp_path, manifest, cells[3])
    edit(
        tmp_path,
        cells[3],
        lambda d: d["invocations"][3].update(route={"execution_mode": "full_frame"}),
    )
    write_attempt(tmp_path / "records", cells[4], None)  # started.json only
    # cells[5] is never run: no folder at all
    put(tmp_path, manifest, cells[6], state="timeout", reason="did not finish in 2 h")

    doc = publish(tmp_path, manifest)

    assert cell_of(doc, "MASK", M1)["state"] == "measured"
    assert cell_of(doc, "GENERATE", M1)["state"] == "measured"
    refused = cell_of(doc, "SUBSET-MASK", M1)
    assert (refused["state"], refused["reason"]) == (
        "refused", f"Refused at this size: {CAPACITY}",
    )  # fmt: skip
    assert cell_of(doc, "MASK-SCAN", M1)["reason"] == "route changed between runs"
    assert cell_of(doc, "MASK", M10)["reason"] == "attempt interrupted"
    assert cell_of(doc, "MASK", "100M")["reason"] == "not run"
    timeout = cell_of(doc, "GENERATE", M10)
    assert (timeout["state"], timeout["reason"]) == ("timeout", "Did not finish in 2 h")
    assert cell_of(doc, "MASK-SCAN", M1)["state"] == "not_measured"


def test_one_timed_run_without_pair_set_is_not_measured_by_name(tmp_path):
    cell = ("SUBSET-MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][4]["checks"].pop("pair_set"))
    got = cell_of(publish(tmp_path, manifest), "SUBSET-MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "required check pair_set missing")


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_a_required_check_must_be_exactly_true(tmp_path, value):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][2]["checks"].update(key_join=value))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "guard failed: key_join")


def test_an_unrequired_failed_check_also_fails_the_run(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][2]["checks"].update(facts=False))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "guard failed: facts"


def test_delivered_rows_changing_between_runs_is_not_measured(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][5]["delivered"]["customers"].update(rows=999))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert got["reason"] == "delivered rows changed between runs"


def test_a_generate_record_in_a_10M_folder_with_1M_rows_fails_the_coordinate_rule(tmp_path):
    cell = ("GENERATE", M10, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, delivered={"customers": sc.SIZES[M1]})
    got = cell_of(publish(tmp_path, manifest), "GENERATE", M10)
    assert got["state"] == "not_measured"
    assert got["reason"].startswith("displayed coordinate")


def test_mask_input_rows_at_another_scale_fail_the_coordinate_rule(tmp_path):
    cell = ("MASK", M10, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["input"][0].update(rows=sc.SIZES[M1]))
    got = cell_of(publish(tmp_path, manifest), "MASK", M10)
    assert got["reason"] == "displayed coordinate: input rows"


@pytest.mark.parametrize(
    "delivered",
    [
        {"customers": 99_999, "orders": 600_000},  # not 10% of the parents
        {"customers": 100_000, "orders": 1_000_001},  # more orders than the source has
    ],
)
def test_subset_delivered_rows_follow_the_scenario_rule(tmp_path, delivered):
    cell = ("SUBSET-MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, delivered=delivered)
    assert cell_of(publish(tmp_path, manifest), "SUBSET-MASK", M1)["reason"] == (
        "displayed coordinate: delivered rows"
    )


def test_subset_input_has_both_tables_and_the_2n_denominator(tmp_path):
    cell = ("SUBSET-MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    got = cell_of(publish(tmp_path, manifest), "SUBSET-MASK", M1)
    assert got["input_rows"] == {"customers": 1_000_000, "orders": 1_000_000}
    assert got["denominator_rows"] == 2_000_000
    assert got["rows_per_s"] == 2_000_000 / got["median_s"]
    assert got["delivered_rows"] == {"customers": 100_000, "orders": 600_000}


def test_a_null_route_that_stays_null_is_one_observed_route(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    for run in range(1, 6):
        edit(tmp_path, cell, lambda d, r=run: d["invocations"][r].update(route=None))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["route"]) == ("measured", None)


def test_the_warmup_is_not_a_timed_run(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, walls=PLAIN_WALLS[:4])  # 4 timed runs and a warmup
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "timed runs missing")


@pytest.mark.parametrize(
    "field, value",
    [
        ("wall_ns", 0),
        ("wall_ns", -5),
        ("wall_ns", True),
        ("wall_ns", 1.5e10),
        ("wall_ns", "9"),
        ("wall_ns", None),
        ("peak_rss_bytes", 0),
        ("peak_rss_bytes", True),
        ("peak_rss_bytes", float("nan")),
    ],
)
def test_a_timed_run_needs_a_positive_integer_time_and_peak(tmp_path, field, value):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][3].update({field: value}))
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "timed run record unusable")


def test_a_timed_run_that_did_not_succeed_is_not_measured(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)

    def fail(doc):
        doc["invocations"][2].update(state="not_measured", reason="runtime error")

    edit(tmp_path, cell, fail)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "runtime error")


# --- AT-11: attempt-level states ---------------------------------------------------------------


@pytest.mark.parametrize(
    "state, reason, want_state, want_reason",
    [
        ("refused", "capacity refusal; code unavailable", "refused", "capacity refusal; code unavailable"),
        ("refused", "disk short", "not_measured", "disk short"),
        ("refused", "class check: cpus, memory_total", "not_measured", "class check: cpus, memory_total"),
        ("refused", "fixture differs from its pins", "not_measured", "fixture differs from its pins"),
        ("failed", "runtime error", "not_measured", "runtime error"),
        ("not_measured", "killed by signal 9 (cause not confirmed)", "not_measured",
         "killed by signal 9 (cause not confirmed)"),
        ("not_measured", "guard failed: marker_scan", "not_measured", "guard failed: marker_scan"),
        ("not_measured", "result unusable", "not_measured", "result unusable"),
        ("timeout", "did not finish in 2 h", "timeout", "Did not finish in 2 h"),
        ("not_measured", "pgmark17@scan.invalid", "not_measured", "attempt record unusable"),
        ("not_measured", "guard failed: pgmark17", "not_measured", "attempt record unusable"),
        ("not_measured", 5, "not_measured", "attempt record unusable"),
        ("bogus", None, "not_measured", "attempt record unusable"),
    ],
)  # fmt: skip
def test_attempt_states_map_to_cell_states(tmp_path, state, reason, want_state, want_reason):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, state=state, reason=reason)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == (want_state, want_reason)
    assert "invocations" not in got


def test_a_missing_pre_scan_check_reads_as_not_in_this_release(tmp_path):
    cell = ("MASK-SCAN", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d["invocations"][1]["checks"].pop("pre_scan"))
    got = cell_of(publish(tmp_path, manifest), "MASK-SCAN", M1)
    assert got["reason"] == "pre-scan not in this release"


def test_the_attempt_level_missing_pre_scan_reason_reads_the_same(tmp_path):
    cell = ("MASK-SCAN", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, state="not_measured", reason="required check pre_scan missing")
    got = cell_of(publish(tmp_path, manifest), "MASK-SCAN", M1)
    assert got["reason"] == "pre-scan not in this release"


def test_an_attempt_with_a_duplicate_key_or_a_foreign_cell_is_unusable(tmp_path):
    a, b = ("MASK", M1, "Medium", H), ("GENERATE", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [a, b])
    put(tmp_path, manifest, a)
    path = tmp_path / "records" / CAMPAIGN / "MASK" / M1 / "Medium" / H / "attempt.json"
    path.write_text(path.read_text()[:-1] + ', "state": "ok"}')
    other = put(tmp_path, manifest, b)
    other["cell"]["scenario"] = "MASK"
    write_json(
        tmp_path / "records" / CAMPAIGN / "GENERATE" / M1 / "Medium" / H / "attempt.json", other
    )
    doc = publish(tmp_path, manifest)
    assert cell_of(doc, "MASK", M1)["reason"] == "attempt record unusable"
    assert cell_of(doc, "GENERATE", M1)["reason"] == "attempt record unusable"


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["input"][0].update(sha256="9" * 64),
        lambda d: d.update(pipeline_sha256="9" * 64),
    ],
)
def test_a_fixture_or_pipeline_that_differs_from_the_manifest_is_not_measured(tmp_path, change):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, change)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert got["reason"] == "fixture or pipeline differs from the manifest"


# --- AT-11: refusals ---------------------------------------------------------------------------


def test_a_provisional_attempt_is_refused_in_release_mode(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, provisional=True)
    with pytest.raises(pub.Refused, match="provisional attempt in release mode"):
        publish(tmp_path, manifest)


def test_a_provisional_attempt_publishes_only_as_provisional_placeholder(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, provisional=True)
    doc = publish(tmp_path, manifest, provisional=True)
    assert doc["provisional"] is True and doc["status"] == "placeholder"
    assert cell_of(doc, "MASK", M1)["state"] == "measured"


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(cli_version="9.9.9"),
        lambda r: r.update(engine_tag="v9.9.9"),
        lambda r: r.update(sha256sums_sha256="d" * 64),
        lambda r: r.update(manifest_sha256="d" * 64),
        lambda r: r.pop("sha256sums_sha256"),
    ],
)
def test_an_attempt_on_another_candidate_is_refused(tmp_path, change):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: change(d["release"]))
    with pytest.raises(pub.Refused, match="candidate other than the manifest"):
        publish(tmp_path, manifest)


def test_a_release_attempt_with_no_release_block_is_refused(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d.update(release=None))
    with pytest.raises(pub.Refused, match="candidate other than the manifest"):
        publish(tmp_path, manifest)


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_a_provisional_flag_that_is_not_a_bool_is_unusable(tmp_path, value):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    edit(tmp_path, cell, lambda d: d.update(provisional=value))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "attempt record unusable"


def test_a_folder_whose_key_is_not_in_the_manifest_is_refused(tmp_path):
    listed, stray = ("MASK", M1, "Medium", H), ("MASK", M1, "Medium", "other")
    manifest = make_manifest(tmp_path, [listed])
    put(tmp_path, manifest, listed)
    put(tmp_path, manifest, stray)
    with pytest.raises(pub.Refused, match="not in the manifest") as raised:
        publish(tmp_path, manifest)
    assert "other" not in str(raised.value)


def test_published_is_refused_when_a_headline_cell_is_not_measured(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell)
    with pytest.raises(pub.Refused, match="headline"):
        publish(tmp_path, manifest, require_published=True)


def test_published_is_derived_from_the_headline_rule(tmp_path):
    cells = [
        (s, z, c, f"h-{c}") for s in ("MASK", "GENERATE") for z in (M1, M10)
        for c in ("Medium", "Laptop")
    ]  # fmt: skip
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        put(tmp_path, manifest, cell)
    doc = publish(tmp_path, manifest, require_published=True)
    assert doc["status"] == "published"
    assert sum(c["state"] == "measured" for c in doc["cells"]) == 8
    edit(tmp_path, cells[0], lambda d: d.update(state="timeout", reason="did not finish in 2 h"))
    assert publish(tmp_path, manifest)["status"] == "placeholder"


def test_the_key_and_the_marker_never_reach_the_site_file(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    secret = "0123456789abcdef" * 4
    put(tmp_path, manifest, cell)

    def taint(doc):
        doc["facts"] = {"key": secret}
        doc["host"]["leak"] = "pgmark99@scan.invalid"
        for run in doc["invocations"]:
            run["facts"] = {"config_sha256": secret}
            run["leak"] = "pgmark99"
        doc["invocations"][1]["reason"] = f"guard failed: {secret}"

    edit(tmp_path, cell, taint)
    text = pub.render(publish(tmp_path, manifest)).decode()
    assert secret not in text and "pgmark" not in text


# --- seeded mutation guards ---------------------------------------------------------------------


def test_the_publisher_carries_one_rule_for_the_required_ids():
    # Every id the guard must produce is an id the publisher can name in a reason.
    ids = {name for names in sc.REQUIRED_CHECKS.values() for name in names}
    for name in ids:
        assert pub.safe_reason(f"required check {name} missing", "MASK") is not None
        assert pub.safe_reason(f"guard failed: {name}", "MASK") is not None


# --- AT-12: reduction, golden output, repeatability, --check ----------------------------------

# Five unequal wall times whose median is invocation 4, peaks whose highest is invocation 2 and
# unequal byte counts. The warmup peak is higher than any timed peak.
WALLS = (4.0, 7.0, 3.0, 5.0, 6.0)
PEAKS = (100_000_000, 300_000_000, 200_000_000, 250_000_000, 150_000_000)
BYTES = (11_000_000, 12_000_000, 13_000_000, 14_000_000, 15_000_000)


def golden_cells() -> list:
    base = [
        ("MASK", M1, "Medium", "dell"),
        ("MASK-REPEAT", M1, "Medium", "dell"),
        ("SUBSET-MASK", M1, "Medium", "dell"),
        ("GENERATE", M1, "Medium", "dell"),
        ("MASK", M1, "Laptop", "mac"),
        ("MASK-REPEAT", M1, "Laptop", "mac"),
        ("MASK", M10, "Laptop", "mac"),
    ]
    return base


def golden_campaign(tmp: Path):
    cells = golden_cells()
    manifest = make_manifest(tmp, cells)
    put(
        tmp,
        manifest,
        cells[0],
        walls=WALLS,
        peaks=PEAKS,
        bytes_per_run=BYTES,
        warmup_peak=900_000_000,
    )
    put(tmp, manifest, cells[1], walls=(5.1, 5.2, 5.3, 5.4, 5.5))
    put(tmp, manifest, cells[2], walls=(20.0, 21.0, 22.0, 23.0, 24.0))
    put(tmp, manifest, cells[3], walls=(10.0, 16.0, 11.0, 12.0, 13.0))
    put(tmp, manifest, cells[4], walls=(10.0, 10.0, 10.0, 10.0, 10.0))
    put(tmp, manifest, cells[5], walls=(11.2, 11.2, 11.2, 11.2, 11.2))  # 12% off
    put(tmp, manifest, cells[6], walls=(30.0, 31.0, 32.0, 33.0, 34.0))
    return manifest


def test_the_reduction_picks_the_median_run_and_the_highest_peak(tmp_path):
    manifest = golden_campaign(tmp_path)
    cell = cell_of(publish(tmp_path, manifest), "MASK", M1, "Medium", "dell")
    assert cell["timed_ns"] == [round(w * 1e9) for w in WALLS]
    assert (cell["median_s"], cell["min_s"], cell["max_s"]) == (5.0, 3.0, 7.0)
    assert cell["rows_per_s"] == 1_000_000 / 5.0
    assert cell["timed_memory"] == list(PEAKS)
    assert cell["memory"] == {
        "value": 300_000_000,
        "unit": "bytes",
        "label": "highest sampled RSS of the process tree, 100 ms, highest of 5 timed runs",
    }
    assert cell["timed_delivered_bytes"] == {"customers": list(BYTES)}
    assert cell["delivered_bytes"] == {
        "label": "from the median run",
        "tables": {"customers": BYTES[3]},
    }
    assert cell["high_variance"] is True
    assert cell["evidence"] == {
        "path": f"docs/records/perf-guide/{CAMPAIGN}/MASK/1M/Medium/dell/",
        "commit": COMMIT,
    }


def test_ties_in_wall_time_go_to_the_lower_invocation(tmp_path):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, walls=(5.0, 5.0, 5.0, 5.0, 9.0), bytes_per_run=[1, 2, 3, 4, 5])
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert got["delivered_bytes"]["tables"] == {"customers": 3}


def test_generate_has_no_input_and_output_rows_per_second(tmp_path):
    doc = publish(tmp_path, golden_campaign(tmp_path))
    got = cell_of(doc, "GENERATE", M1, "Medium", "dell")
    assert got["input_rows"] == {} and got["input_bytes"] == {}
    assert got["delivered_rows"] == {"customers": 1_000_000}
    assert got["denominator_rows"] == 1_000_000
    assert got["rows_per_s"] == 1_000_000 / got["median_s"]
    assert got["delivered_bytes"]["tables"] == {"customers": 10_000_003}


def test_high_variance_is_set_above_one_and_a_half_only(tmp_path):
    cells = [
        ("MASK", M1, "Medium", H),
        ("GENERATE", M1, "Medium", H),
        ("SUBSET-MASK", M1, "Medium", H),
    ]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0], walls=(10.0, 16.0, 11.0, 12.0, 13.0))  # 1.6
    put(tmp_path, manifest, cells[1], walls=(10.0, 15.0, 11.0, 12.0, 13.0))  # exactly 1.5
    put(tmp_path, manifest, cells[2], walls=(10.0, 14.0, 11.0, 12.0, 13.0))  # 1.4
    doc = publish(tmp_path, manifest)
    flags = [cell_of(doc, s, M1)["high_variance"] for s in ("MASK", "GENERATE", "SUBSET-MASK")]
    assert flags == [True, False, False]


def test_a_host_12_percent_off_has_every_cell_not_measured(tmp_path):
    doc = publish(tmp_path, golden_campaign(tmp_path))
    for scenario, size in (("MASK", M1), ("MASK-REPEAT", M1), ("MASK", M10)):
        got = cell_of(doc, scenario, size, "Laptop", "mac")
        assert (got["state"], got["reason"]) == ("not_measured", "host failed repeatability")
        assert "median_s" not in got
    assert doc["repeatability"] == {"dell": "passed", "mac": "failed"}
    assert cell_of(doc, "MASK", M1, "Medium", "dell")["state"] == "measured"


def test_ten_percent_is_the_edge_of_repeatability(tmp_path):
    cells = [("MASK", M1, "Medium", H), ("MASK-REPEAT", M1, "Medium", H)]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0], walls=(10.0,) * 5)
    put(tmp_path, manifest, cells[1], walls=(11.0,) * 5)  # exactly 10%: passes
    assert publish(tmp_path, manifest)["repeatability"] == {H: "passed"}


def test_repeatability_not_shown_is_noted_on_the_host_cells(tmp_path):
    cells = [
        ("MASK", M1, "Medium", H),
        ("MASK-REPEAT", M1, "Medium", H),
        ("GENERATE", M1, "Medium", H),
    ]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0])
    put(tmp_path, manifest, cells[2])  # the repeat cell was never run
    doc = publish(tmp_path, manifest)
    assert doc["repeatability"] == {H: "not_shown"}
    assert cell_of(doc, "MASK", M1)["note"] == "repeatability not shown"
    assert cell_of(doc, "GENERATE", M1)["note"] == "repeatability not shown"
    assert cell_of(doc, "MASK", M1)["state"] == "measured"


def test_the_output_equals_the_golden_file(tmp_path):
    doc = publish(tmp_path, golden_campaign(tmp_path))
    assert pub.render(doc) == GOLDEN.read_bytes()


def test_render_is_stable_and_ends_with_one_newline(tmp_path):
    doc = publish(tmp_path, golden_campaign(tmp_path))
    text = pub.render(doc).decode()
    assert text.endswith("}\n") and not text.endswith("\n\n")
    assert json.loads(text) == doc


def test_the_site_file_has_the_schema_1_members(tmp_path):
    doc = publish(tmp_path, golden_campaign(tmp_path))
    assert doc["schema_version"] == 1 and doc["generated_by"] == "scripts/bench/publish.py"
    assert doc["release_version"] == "1.0.0"
    assert doc["evidence"] == {
        "repository": "decoy-data/decoy",
        "commit": COMMIT,
        "campaign": CAMPAIGN,
    }
    assert doc["status"] == "placeholder" and "provisional" not in doc
    assert {c["id"] for c in doc["classes"]} == {"Medium", "Laptop"}
    assert {s["id"] for s in doc["scenarios"]} == {"MASK", "MASK-REPEAT", "SUBSET-MASK", "GENERATE"}
    gen = next(s for s in doc["scenarios"] if s["id"] == "GENERATE")
    assert gen["denominator"] == "output_rows" and "sequence" in gen["strategies"]
    mask = next(s for s in doc["scenarios"] if s["id"] == "MASK")
    assert mask["denominator"] == "input_rows" and "bucketize" in mask["strategies"]


def test_the_coordinate_rule_names_the_path_scale_class_and_host():
    cell = {
        "scenario": "MASK", "rows_per_table": 1_000_000, "class": "Medium", "host": "h",
        "input_rows": {"customers": 1_000_000}, "delivered_rows": {"customers": 1_000_000},
        "evidence": {"path": f"docs/records/perf-guide/{CAMPAIGN}/MASK/1M/Medium/h/", "commit": COMMIT},
    }  # fmt: skip
    assert pub.coordinate_problem(cell) is None
    for name, value in (
        ("MASK/1M", "MASK/10M"),
        ("Medium", "Small"),
        ("/h/", "/g/"),
        ("MASK", "GENERATE"),
    ):
        bad = {
            **cell,
            "evidence": {**cell["evidence"], "path": cell["evidence"]["path"].replace(name, value)},
        }
        assert pub.coordinate_problem(bad) == "displayed coordinate: record path", name
    assert pub.coordinate_problem({**cell, "rows_per_table": 10_000_000}) is not None


# --- --check and the command line ---------------------------------------------------------------


def args(tmp: Path, *more: str) -> list[str]:
    return ["--campaign", str(tmp / "manifest.json"), "--records", str(tmp / "records"), *more]


def test_check_passes_on_the_published_file_and_fails_after_any_byte_change(tmp_path, capsys):
    golden_campaign(tmp_path)
    out = tmp_path / "performance.json"
    assert pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)]) == 0
    assert out.read_bytes() == GOLDEN.read_bytes()
    assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", COMMIT]) == 0
    original = out.read_bytes()
    for position in (0, len(original) // 2, len(original) - 2):
        changed = bytearray(original)
        changed[position] ^= 0x01
        out.write_bytes(bytes(changed))
        assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", COMMIT]) == 1
    out.write_bytes(original + b"\n")
    assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", COMMIT]) == 1
    capsys.readouterr()


def test_check_fails_when_a_record_changed_after_publishing(tmp_path):
    golden_campaign(tmp_path)
    out = tmp_path / "performance.json"
    pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)])
    edit(tmp_path, golden_cells()[0], lambda d: d["invocations"][1].update(wall_ns=1_000_000_000))
    assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", COMMIT]) == 1


def test_check_needs_a_readable_file_and_the_commit_from_the_command_line(tmp_path):
    golden_campaign(tmp_path)
    out = tmp_path / "performance.json"
    assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", COMMIT]) == 1
    pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)])
    assert pub.main([*args(tmp_path), "--check", str(out)]) == 2  # no commit named
    other = "e" + COMMIT[1:]  # the file's own commit is not trusted over the one named
    assert pub.main([*args(tmp_path), "--check", str(out), "--evidence-commit", other]) == 1


def test_an_existing_sibling_staging_name_is_left_alone(tmp_path):
    golden_campaign(tmp_path)
    out = tmp_path / "performance.json"
    sibling = tmp_path / "performance.json.tmp"
    sibling.write_text("mine")
    pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)])
    assert sibling.read_text() == "mine" and out.read_bytes() == GOLDEN.read_bytes()
    assert sorted(p.name for p in tmp_path.glob("performance.json*")) == [
        "performance.json",
        "performance.json.tmp",
    ]


def test_a_refusal_exits_1_without_writing_the_file(tmp_path, capsys):
    cell = ("MASK", M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, provisional=True)
    out = tmp_path / "performance.json"
    code = pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)])
    assert code == 1 and not out.exists()
    assert "provisional attempt in release mode" in capsys.readouterr().err


def test_an_unreadable_manifest_or_a_bad_commit_is_refused(tmp_path, capsys):
    golden_campaign(tmp_path)
    out = tmp_path / "p.json"
    assert pub.main([*args(tmp_path), "--evidence-commit", "abc", "--out", str(out)]) == 2
    (tmp_path / "manifest.json").write_bytes(b"\xff")
    assert pub.main([*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out)]) == 1
    assert not out.exists()
    capsys.readouterr()


def test_require_published_exits_1_when_the_headline_rule_fails(tmp_path):
    golden_campaign(tmp_path)
    out = tmp_path / "p.json"
    code = pub.main(
        [*args(tmp_path), "--evidence-commit", COMMIT, "--out", str(out), "--require-published"]
    )
    assert code == 1 and not out.exists()


def test_the_module_has_the_documented_constants():
    assert pub.REPOSITORY == "decoy-data/decoy" and pub.RECORDS_PREFIX == "docs/records/perf-guide"
    assert attempt_doc and ROUTE


# --- review round 1: values that must not reach the file --------------------------------------


def one_cell(tmp_path, scenario="MASK", **options):
    cell = (scenario, M1, "Medium", H)
    manifest = make_manifest(tmp_path, [cell])
    put(tmp_path, manifest, cell, **options)
    return cell, manifest


@pytest.mark.parametrize(
    "route",
    [
        {"execution_mode": "somewhere"},
        {"execution_mode": ["out_of_core"]},
        {"native": {"applicable": 1, "state": "native"}},
        {"native": {"applicable": True, "state": {"x": 1}}},
        {"route_reason": "UPPER SPACE"},
        {"chunked": "yes"},
        "out_of_core",
    ],
)
def test_a_route_outside_the_engines_model_is_not_copied(tmp_path, route):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: [r.update(route=route) for r in d["invocations"][1:]])
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "timed run record unusable")


def test_a_machine_type_that_is_not_a_known_class_type_is_not_published(tmp_path):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d["host"].update(machine_type="0123456789abcdef"))
    doc = publish(tmp_path, manifest)
    assert doc["classes"][0]["machine_type"] is None
    assert "0123456789abcdef" not in pub.render(doc).decode()


@pytest.mark.parametrize(
    "reason", ["class check: alice", "class check: cpus, bob", "class check: "]
)
def test_a_class_check_reason_names_only_known_codes(tmp_path, reason):
    _, manifest = one_cell(tmp_path, state="refused", reason=reason)
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "attempt record unusable"


def test_every_code_the_class_checks_return_is_a_known_failure_code():
    from scripts.bench import _limits

    mac = _limits.HostFacts("darwin", 1, 1, None, None, ("x",), "no")
    linux = _limits.HostFacts("linux", 1, 1, (("cgroup_limit", "r"),), "m", ("x",), None)
    bundle = _limits.BundleValues(1, 1)
    codes = set(_limits.check_host(sc.CLASSES["Laptop"], mac))
    codes |= set(_limits.check_host(sc.CLASSES["Medium"], linux))
    codes |= set(_limits.check_host(sc.CLASSES["Small"], mac))
    codes |= set(_limits.check_resources(sc.CLASSES["Medium"], {}, bundle))
    assert codes and codes <= _limits.CLASS_FAILURE_CODES


def test_exactly_ten_percent_in_integer_nanoseconds_passes_repeatability(tmp_path):
    cells = [("MASK", M1, "Medium", H), ("MASK-REPEAT", M1, "Medium", H)]
    manifest = make_manifest(tmp_path, cells)
    put(tmp_path, manifest, cells[0], walls=(1.0,) * 5)
    put(tmp_path, manifest, cells[1], walls=(1.1,) * 5)  # 1_100_000_000 ns
    assert publish(tmp_path, manifest)["repeatability"] == {H: "passed"}
    edit(
        tmp_path,
        cells[1],
        lambda d: [r.update(wall_ns=1_100_000_001) for r in d["invocations"][1:]],
    )
    assert publish(tmp_path, manifest)["repeatability"] == {H: "failed"}


@pytest.mark.parametrize("reason", [["a"], {"a": 1}, 7, None])
def test_a_refusal_with_a_non_text_reason_costs_only_its_own_cell(tmp_path, reason):
    cell, manifest = one_cell(tmp_path, state="refused", reason="x")
    edit(tmp_path, cell, lambda d: d.update(reason=reason))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "attempt record unusable"


def test_generate_with_a_recorded_source_table_is_unusable(tmp_path):
    cell, manifest = one_cell(tmp_path, "GENERATE")
    extra = {
        "table": "customers",
        "file": "customers.parquet",
        "rows": 1,
        "bytes": 1,
        "sha256": "1" * 64,
    }
    edit(tmp_path, cell, lambda d: d.update(input=[extra]))
    assert (
        cell_of(publish(tmp_path, manifest), "GENERATE", M1)["reason"] == "attempt record unusable"
    )


def test_a_mask_input_without_a_recorded_digest_is_not_measured(tmp_path):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d["input"][0].pop("sha256"))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == (
        "fixture or pipeline differs from the manifest"
    )


@pytest.mark.parametrize("which", ["copied", "missing"])
def test_five_copies_of_one_invocation_are_not_five_measurements(tmp_path, which):
    cell, manifest = one_cell(tmp_path)

    def change(doc):
        for run in doc["invocations"][1:]:
            if which == "copied":
                run["invocation_id"] = "same"
            else:
                run.pop("invocation_id")

    edit(tmp_path, cell, change)
    got = cell_of(publish(tmp_path, manifest), "MASK", M1)
    assert (got["state"], got["reason"]) == ("not_measured", "timed run record unusable")


@pytest.mark.parametrize("schema", [True, 1.0, "1", None])
def test_the_attempt_schema_must_be_the_integer_one(tmp_path, schema):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d.update(schema=schema))
    assert cell_of(publish(tmp_path, manifest), "MASK", M1)["reason"] == "attempt record unusable"


def test_a_field_the_engine_adds_to_the_route_is_dropped_not_copied(tmp_path):
    cell, manifest = one_cell(tmp_path)
    secret = "0123456789abcdef" * 4
    route = {
        **ROUTE,
        "sink": "parquet",
        "leak": secret,
        "native": {**ROUTE["native"], "extra": secret},
    }
    edit(tmp_path, cell, lambda d: [r.update(route=route) for r in d["invocations"][1:]])
    doc = publish(tmp_path, manifest)
    got = cell_of(doc, "MASK", M1)
    assert (got["state"], got["route"]) == ("measured", ROUTE)
    assert secret not in pub.render(doc).decode()


@pytest.mark.parametrize("machine_type", [["n2-standard-16"], {"a": 1}, 5])
def test_a_machine_type_of_the_wrong_type_is_null_not_a_crash(tmp_path, machine_type):
    cell, manifest = one_cell(tmp_path)
    edit(tmp_path, cell, lambda d: d["host"].update(machine_type=machine_type))
    assert publish(tmp_path, manifest)["classes"][0]["machine_type"] is None


def test_a_generate_input_list_with_a_null_entry_is_unusable(tmp_path):
    cell, manifest = one_cell(tmp_path, "GENERATE")
    edit(tmp_path, cell, lambda d: d.update(input=[None]))
    assert (
        cell_of(publish(tmp_path, manifest), "GENERATE", M1)["reason"] == "attempt record unusable"
    )


# --- S5b: the 64 GiB class is gone ---------------------------------------------------------------


def test_the_headline_holds_on_medium_and_laptop_without_small(tmp_path):
    cells = [
        (s, z, c, f"h-{c}")
        for s in ("MASK", "GENERATE")
        for z in (M1, M10)
        for c in ("Medium", "Laptop")
    ]
    manifest = make_manifest(tmp_path, cells)
    for cell in cells:
        put(tmp_path, manifest, cell)
    doc = publish(tmp_path, manifest)
    assert pub.headline_holds(doc["cells"]) is True
    without = [
        c
        for c in doc["cells"]
        if (c["scenario"], c["class"], c["rows_per_table"]) != ("GENERATE", "Laptop", 10_000_000)
    ]
    assert pub.headline_holds(without) is False


def test_a_manifest_cell_of_the_retired_class_is_refused(tmp_path):
    cell = ("MASK", M1, "Large", H)
    with pytest.raises(rel.ManifestRefused, match="manifest_cell"):
        make_manifest(tmp_path, [cell])


def test_the_provisional_command_line_refuses_the_retired_class():
    from scripts.bench import run as bench_run

    argv = ["--provisional", "--decoy", "decoy", "--cell", "MASK/1M", "--class"]
    with pytest.raises(SystemExit) as refused:
        bench_run.build_parser().parse_args([*argv, "Large"])
    assert refused.value.code == 2
    assert bench_run.build_parser().parse_args([*argv, "Medium"]).cls == "Medium"
