"""AT-8 (mask, scan and generate parts) of PERF-GUIDE: the result checks of one invocation.

Each case starts from a real `decoy run` at 1k rows on the installed dev CLI, then edits the
delivered file (the result document stays as the CLI wrote it, so it agrees with the wrong output)
and expects the one check that owns the defect to fail. The subset cases at the end run the same
way over a real SUBSET-MASK run; the SQL itself is covered in `test_subset_sql.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from scripts.bench import _attempt as at
from scripts.bench import _guard as g
from scripts.bench import fixtures as fx
from scripts.bench import scenarios as sc

ROWS = sc.SUBSET_1K_ROWS
KEY_HEX = "ab" * sc.KEY_BYTES
MARKER = "pgmark424242"


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    return fx.write_fixture(
        tmp_path_factory.mktemp("fx"), ("customers", "orders"), ROWS, row_group_rows=ROWS
    )


def _real_run(tmp_path_factory, fixture_dir, sid, transform=lambda text: text) -> Path:
    folder = tmp_path_factory.mktemp(sid.lower())
    (folder / "out").mkdir()
    pipeline = folder / "pipeline.decoy"
    pipeline.write_text(transform(sc.render_pipeline(sid, src=fixture_dir, out=Path(), rows=ROWS)))
    env = {"PATH": os.environ["PATH"], "HOME": str(folder), sc.KEY_ENV: KEY_HEX}
    cmd = [sys.executable, "-m", "decoy", *at.run_arguments(sid, pipeline), "--no-native"]
    done = subprocess.run(cmd, env=env, cwd=folder, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-400:]
    return folder


def _unmasked_email(text: str) -> str:
    return text.replace("    email      : faker(person_email)\n", "    keep email\n")


@pytest.fixture(scope="module")
def runs(tmp_path_factory, fixture_dir):
    return {
        "MASK": _real_run(tmp_path_factory, fixture_dir, "MASK"),
        "MASK-SCAN": _real_run(tmp_path_factory, fixture_dir, "MASK-SCAN"),
        "SUBSET-MASK": _real_run(tmp_path_factory, fixture_dir, "SUBSET-MASK"),
        "GENERATE": _real_run(tmp_path_factory, fixture_dir, "GENERATE"),
        "WARNED": _real_run(tmp_path_factory, fixture_dir, "MASK-SCAN", _unmasked_email),
    }


def _copy(runs, name, tmp_path) -> Path:
    folder = tmp_path / "inv"
    shutil.copytree(runs[name], folder)
    return folder


def _context(folder, fixture_dir, sid, **kw):
    return at.AttemptContext(sid, ROWS, fixture_dir, folder / "pipeline.decoy", **kw)


_DEFAULT = object()


def _check(folder, fixture_dir, sid, *, ref=_DEFAULT, calibration=False, **kw) -> at.GuardOutcome:
    """Run the guard. SUBSET-MASK gets the frozen 1k reference unless `ref` says otherwise."""
    if ref is _DEFAULT:
        ref = sc.SUBSET_1K_DIGEST if sid == "SUBSET-MASK" else None
    guard = g.make_check(sid, subset_reference=ref, calibration=calibration)
    return guard(folder, _context(folder, fixture_dir, sid, **kw))


def _edit(folder, table, change):
    """Rewrite one delivered table; `change(table)` returns the edited pyarrow table."""
    path = folder / "out" / f"{table}.parquet"
    edited = change(pq.read_table(path))
    pq.write_table(edited, path)


def _set(table: pa.Table, name: str, values) -> pa.Table:
    index = table.schema.get_field_index(name)
    return table.set_column(index, name, values)


def _result(folder, change):
    path = folder / "result.json"
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc))


OWNED = {
    "MASK": set(sc.REQUIRED_CHECKS["MASK"]),
    "MASK-SCAN": set(sc.REQUIRED_CHECKS["MASK-SCAN"]),
    "GENERATE": set(sc.REQUIRED_CHECKS["GENERATE"]),
    "SUBSET-MASK": set(sc.REQUIRED_CHECKS["SUBSET-MASK"]),
}


@pytest.mark.parametrize("sid", ["MASK", "MASK-SCAN", "SUBSET-MASK", "GENERATE"])
def test_a_real_correct_run_passes_every_owned_check(sid, runs, fixture_dir, tmp_path):
    outcome = _check(_copy(runs, sid, tmp_path), fixture_dir, sid)
    assert set(outcome.checks) == OWNED[sid]
    assert all(outcome.checks.values()), outcome.checks
    assert len(outcome.facts["config_sha256"]) == 64


def _fails(sid, runs, fixture_dir, tmp_path, check_id, edit=None, result=None, **kw):
    folder = _copy(runs, sid, tmp_path)
    if edit:
        edit(folder)
    if result:
        _result(folder, result)
    outcome = _check(folder, fixture_dir, sid, **kw)
    assert outcome.checks[check_id] is False
    return outcome


# --- passing cases that must stay passing ------------------------------------------------------


def test_a_zero_day_shift_and_a_boundary_bucket_pass(runs, fixture_dir, tmp_path):
    source = tmp_path / "source"
    shutil.copytree(fixture_dir, source)
    table = pq.read_table(source / "customers.parquet")
    first = table.to_pylist()[0]
    # One source balance exactly on a bucket boundary, labelled with its own value.
    table = _set(table, "balance", pa.array([1200.0, *table["balance"].to_pylist()[1:]]))
    pq.write_table(table, source / "customers.parquet")
    folder = _copy(runs, "MASK", tmp_path)

    def edit(delivered):
        labels = delivered["balance"].to_pylist()
        dates = delivered["birth_date"].to_pylist()
        ids = delivered["customer_id"].to_pylist()
        at_row = ids.index(first["customer_id"])
        labels[at_row] = "1200"
        dates[at_row] = first["birth_date"]  # a zero-day shift on this row
        out = _set(delivered, "balance", pa.array(labels))
        return _set(out, "birth_date", pa.array(dates, pa.date32()))

    _edit(folder, "customers", edit)
    outcome = _check(folder, source, "MASK")
    assert outcome.checks["column_predicates"] is True


# --- failing cases, by check id ----------------------------------------------------------------


def _mask_edit(name, values):
    return lambda folder: _edit(folder, "customers", lambda t: _set(t, name, values(t)))


def test_an_unmasked_value_fails_marker_scan(runs, fixture_dir, tmp_path):
    source = pq.read_table(fixture_dir / "customers.parquet")
    by_id = dict(zip(source["customer_id"].to_pylist(), source["first_name"].to_pylist()))
    edit = _mask_edit(
        "first_name", lambda t: pa.array([by_id[i] for i in t["customer_id"].to_pylist()])
    )
    _fails("MASK", runs, fixture_dir, tmp_path, "marker_scan", edit)


def test_markers_rotated_between_rows_fail_marker_scan(runs, fixture_dir, tmp_path):
    source = pq.read_table(fixture_dir / "customers.parquet")["last_name"].to_pylist()
    edit = _mask_edit("last_name", lambda t: pa.array(source[1:] + source[:1]))
    _fails("MASK", runs, fixture_dir, tmp_path, "marker_scan", edit)


def test_a_permuted_unmasked_output_fails(runs, fixture_dir, tmp_path):
    def edit(folder):
        shutil.copy(fixture_dir / "customers.parquet", folder / "out" / "customers.parquet")

    outcome = _fails("MASK", runs, fixture_dir, tmp_path, "schema", edit)
    assert outcome.checks["marker_scan"] is False


def test_a_sampled_key_that_appears_twice_fails_key_join(runs, fixture_dir, tmp_path):
    edit = _mask_edit(
        "customer_id",
        lambda t: pa.array([t["customer_id"][0].as_py()] * 2 + t["customer_id"].to_pylist()[2:]),
    )
    _fails("MASK", runs, fixture_dir, tmp_path, "key_join", edit)


def test_a_sampled_key_matching_two_source_rows_fails_key_join(runs, fixture_dir, tmp_path):
    source = tmp_path / "source"
    shutil.copytree(fixture_dir, source)
    path = source / "customers.parquet"
    table = pq.read_table(path)
    pq.write_table(pa.concat_tables([table, table.slice(0, 1)]), path)

    folder = _copy(runs, "MASK", tmp_path)
    outcome = _check(folder, source, "MASK")
    assert outcome.checks["key_join"] is False


def test_an_unmasked_date_column_fails_column_predicates(runs, fixture_dir, tmp_path):
    source = pq.read_table(fixture_dir / "customers.parquet")
    by_id = dict(zip(source["customer_id"].to_pylist(), source["birth_date"].to_pylist()))
    edit = _mask_edit(
        "birth_date",
        lambda t: pa.array([by_id[i] for i in t["customer_id"].to_pylist()], pa.date32()),
    )
    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", edit)


def test_a_date_moved_past_the_window_fails(runs, fixture_dir, tmp_path):
    edit = _mask_edit(
        "birth_date",
        lambda t: pc.add(t["birth_date"].cast(pa.int32()), pa.scalar(40, pa.int32())).cast(
            pa.date32()
        ),
    )
    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", edit)


def test_an_unmasked_amount_column_fails_schema(runs, fixture_dir, tmp_path):
    source = pq.read_table(fixture_dir / "customers.parquet")
    by_id = dict(zip(source["customer_id"].to_pylist(), source["balance"].to_pylist()))
    edit = _mask_edit(
        "balance", lambda t: pa.array([by_id[i] for i in t["customer_id"].to_pylist()])
    )
    outcome = _fails("MASK", runs, fixture_dir, tmp_path, "schema", edit)
    assert outcome.checks["column_predicates"] is False


def test_a_wrong_bucket_label_fails(runs, fixture_dir, tmp_path):
    edit = _mask_edit("balance", lambda t: pa.array(["7"] * t.num_rows))
    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", edit)


def test_a_type_change_with_names_and_counts_kept_fails_schema(runs, fixture_dir, tmp_path):
    edit = _mask_edit("customer_id", lambda t: t["customer_id"].cast(pa.string()))
    _fails("MASK", runs, fixture_dir, tmp_path, "schema", edit)


def test_a_change_of_one_fields_nullability_fails_schema(runs, fixture_dir, tmp_path):
    def edit(folder):
        path = folder / "out" / "customers.parquet"
        table = pq.read_table(path)
        fields = [f.with_nullable(False) if f.name == "status" else f for f in table.schema]
        pq.write_table(table.cast(pa.schema(fields)), path)

    _fails("MASK", runs, fixture_dir, tmp_path, "schema", edit)


def test_an_erased_nullable_column_fails_column_predicates(runs, fixture_dir, tmp_path):
    edit = _mask_edit("street", lambda t: pa.nulls(t.num_rows, pa.string()))
    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", edit)


def test_a_marker_free_constant_other_than_redacted_fails(runs, fixture_dir, tmp_path):
    edit = _mask_edit("ssn", lambda t: pa.array(["000-00-0000"] * t.num_rows))
    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", edit)


def test_a_collapsed_email_column_fails_column_predicates(runs, fixture_dir, tmp_path):
    def collapse(t):
        keep = pc.is_valid(t["email"])
        return pc.if_else(keep, "same@example.org", pa.scalar(None, pa.string()))

    _fails("MASK", runs, fixture_dir, tmp_path, "column_predicates", _mask_edit("email", collapse))


def test_dropping_the_null_rule_lets_an_erased_column_through(
    runs, fixture_dir, tmp_path, monkeypatch
):
    # Seeded mutation: with the predicate gone the erased-column case above would not fail.
    monkeypatch.setattr(g, "_null_ok", lambda rule, out, src: True)
    folder = _copy(runs, "MASK", tmp_path)
    _mask_edit("street", lambda t: pa.nulls(t.num_rows, pa.string()))(folder)
    assert _check(folder, fixture_dir, "MASK").checks["column_predicates"] is True


def test_demanding_a_per_row_date_change_rejects_a_zero_shift(
    runs, fixture_dir, tmp_path, monkeypatch
):
    # Seeded mutation: a stricter predicate fails the legal zero-day shift case.
    monkeypatch.setattr(g.scenarios, "DATE_SHIFT_MIN_CHANGED", 1.0)
    folder = _copy(runs, "MASK", tmp_path)
    source = pq.read_table(fixture_dir / "customers.parquet")
    first = dict(zip(source["customer_id"].to_pylist(), source["birth_date"].to_pylist()))

    def zero(t):
        ids = t["customer_id"].to_pylist()
        dates = t["birth_date"].to_pylist()
        dates[0] = first[ids[0]]
        return pa.array(dates, pa.date32())

    _mask_edit("birth_date", zero)(folder)
    assert _check(folder, fixture_dir, "MASK").checks["column_predicates"] is False


# --- MASK-SCAN ---------------------------------------------------------------------------------


def test_an_ordinary_mask_result_is_no_pre_scan_evidence(runs, fixture_dir, tmp_path):
    # Every run carries the check, with the same count, so the scan policy tells them apart.
    folder = _copy(runs, "MASK", tmp_path)
    checks = json.loads((folder / "result.json").read_text())["checks"]
    assert [(c["id"], c["status"]) for c in checks] == [(sc.PRE_SCAN_CHECK_ID, "passed")]
    assert _check(folder, fixture_dir, "MASK-SCAN").checks["pre_scan"] is False


def test_a_program_with_another_scan_policy_fails(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "MASK-SCAN", tmp_path)
    program = folder / "pipeline.decoy"
    text = program.read_text()
    program.write_text(text.replace("(regex)", "(regex, on_findings: fail)"))
    assert program.read_text() != text
    assert _check(folder, fixture_dir, "MASK-SCAN").checks["pre_scan"] is False


def test_a_warned_pre_scan_fails(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "WARNED", tmp_path)
    assert _check(folder, fixture_dir, "MASK-SCAN").checks["pre_scan"] is False


def test_a_wrong_pre_scan_count_fails(runs, fixture_dir, tmp_path):
    def wrong(doc):
        for c in doc["checks"]:
            if c["id"] == sc.PRE_SCAN_CHECK_ID:
                c["counts"]["pass"] += 1

    _fails("MASK-SCAN", runs, fixture_dir, tmp_path, "pre_scan", result=wrong)


# --- GENERATE ----------------------------------------------------------------------------------


def _generate_edit(name, values):
    return lambda folder: _edit(folder, "customers", lambda t: _set(t, name, values(t)))


def test_a_generated_column_of_nulls_fails(runs, fixture_dir, tmp_path):
    edit = _generate_edit("street", lambda t: pa.nulls(t.num_rows, pa.string()))
    _fails("GENERATE", runs, fixture_dir, tmp_path, "generate_domains", edit)


@pytest.mark.parametrize(
    "name, values",
    [
        ("customer_id", lambda t: pa.array([1] * t.num_rows, pa.int64())),
        ("status", lambda t: pa.array(["unknown"] * t.num_rows)),
        ("birth_date", lambda t: pa.array(["not a date"] * t.num_rows)),
        ("city", lambda t: pa.array([""] * t.num_rows)),
        ("balance", lambda t: pa.array([-1.0] * t.num_rows)),
    ],
)
def test_a_generated_column_outside_its_domain_fails(name, values, runs, fixture_dir, tmp_path):
    _fails(
        "GENERATE", runs, fixture_dir, tmp_path, "generate_domains", _generate_edit(name, values)
    )


def _drop_last(folder):
    _edit(folder, "customers", lambda t: t.slice(0, ROWS - 1))


def test_a_generate_row_count_other_than_asked_fails_rows(runs, fixture_dir, tmp_path):
    edit = _drop_last
    _fails("GENERATE", runs, fixture_dir, tmp_path, "rows", edit)


def test_a_mask_row_count_other_than_the_source_fails_rows(runs, fixture_dir, tmp_path):
    edit = _drop_last
    _fails("MASK", runs, fixture_dir, tmp_path, "rows", edit)


# --- result_doc --------------------------------------------------------------------------------


def _config(value):
    def change(doc):
        doc["config"]["file_sha256"] = value

    return change


def test_the_digest_is_the_tagged_hash_of_the_rendered_file(runs, fixture_dir, tmp_path):
    import hashlib

    folder = _copy(runs, "MASK", tmp_path)
    expected = hashlib.sha256((folder / "pipeline.decoy").read_bytes()).hexdigest()
    doc = json.loads((folder / "result.json").read_text())
    assert doc["config"]["file_sha256"] == "sha256:" + expected
    assert _check(folder, fixture_dir, "MASK").facts == {"config_sha256": expected}


@pytest.mark.parametrize(
    "value",
    [None, "sha256:" + "0" * 64, "0" * 64, "sha256:" + sc.pipeline_sha256("MASK")],
    ids=["null", "other file", "untagged", "template digest"],
)
def test_a_config_digest_that_is_not_the_rendered_file_fails(value, runs, fixture_dir, tmp_path):
    outcome = _fails("MASK", runs, fixture_dir, tmp_path, "result_doc", result=_config(value))
    assert outcome.facts == {}


def test_an_invocation_id_seen_earlier_fails(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "MASK", tmp_path)
    ident = json.loads((folder / "result.json").read_text())["invocation_id"]
    assert _check(folder, fixture_dir, "MASK", seen_ids=("other",)).checks["result_doc"] is True
    assert _check(folder, fixture_dir, "MASK", seen_ids=(ident,)).checks["result_doc"] is False


def test_a_null_invocation_id_fails(runs, fixture_dir, tmp_path):
    def null(doc):
        doc["invocation_id"] = None

    _fails("MASK", runs, fixture_dir, tmp_path, "result_doc", result=null)


def test_the_identity_callable_decides_when_it_is_set(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "MASK", tmp_path)
    accept = _check(folder, fixture_dir, "MASK", identity=lambda cli, engine: True)
    refuse = _check(folder, fixture_dir, "MASK", identity=lambda cli, engine: False)
    assert accept.checks["result_doc"] is True and refuse.checks["result_doc"] is False


# --- bounded memory and quiet failures ---------------------------------------------------------


def test_marker_scan_and_key_join_finish_on_100k_rows_with_16_mb(runs, tmp_path, monkeypatch):
    rows = 100_000
    big = fx.write_fixture(tmp_path / "fx", ("customers",), rows, row_group_rows=5_000)
    source = pq.read_table(big / "customers.parquet")
    n = source.num_rows
    folder = tmp_path / "inv"
    (folder / "out").mkdir(parents=True)
    shutil.copy(runs["MASK"] / "result.json", folder / "result.json")
    masked = {name: source[name] for name in source.column_names}
    for name in ("first_name", "last_name", "email", "phone", "ssn", "street", "city", "postcode"):
        masked[name] = pc.binary_join_element_wise(
            "m", pc.cast(source["customer_id"], pa.string()), ""
        )
    masked["balance"] = pa.array(["0"] * n)
    pq.write_table(pa.table(masked), folder / "out" / "customers.parquet", row_group_size=5_000)
    monkeypatch.setattr(g, "MEMORY_LIMIT", "16MB")
    context = at.AttemptContext("MASK", rows, big, folder / "pipeline.decoy")
    session = g._Session(folder, context)
    try:
        assert g.marker_scan(session) is True
        assert g.key_join(session) is True
        assert len(session.sample("customers")[0]) == g.SAMPLE_KEYS
    finally:
        session.close()
    assert not (folder / g.SPILL_DIR).exists()


def test_a_check_that_raises_is_false_and_says_nothing(
    runs, fixture_dir, tmp_path, monkeypatch, capsys
):
    def boom(session):
        raise ValueError(MARKER)

    monkeypatch.setitem(g.CHECKS, "marker_scan", boom)
    outcome = _check(_copy(runs, "MASK", tmp_path), fixture_dir, "MASK")
    assert outcome.checks["marker_scan"] is False
    assert MARKER not in repr(outcome) + capsys.readouterr().out


# --- subset checks over a real SUBSET-MASK run ------------------------------------------------


def test_the_subset_digest_is_a_fact_and_equals_the_frozen_one(runs, fixture_dir, tmp_path):
    outcome = _check(_copy(runs, "SUBSET-MASK", tmp_path), fixture_dir, "SUBSET-MASK")
    assert outcome.facts["subset_digest"] == sc.SUBSET_1K_DIGEST
    assert outcome.checks["subset_rows"] is True and outcome.checks["pair_set"] is True


def test_a_missing_reference_fails_subset_rows(runs, fixture_dir, tmp_path):
    outcome = _check(_copy(runs, "SUBSET-MASK", tmp_path), fixture_dir, "SUBSET-MASK", ref=None)
    assert outcome.checks["subset_rows"] is False and outcome.checks["pair_set"] is True


def test_a_reference_that_differs_fails_subset_rows(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "SUBSET-MASK", tmp_path)
    outcome = _check(folder, fixture_dir, "SUBSET-MASK", ref="0" * 64)
    assert outcome.checks["subset_rows"] is False
    assert outcome.facts["subset_digest"] == sc.SUBSET_1K_DIGEST  # the digest is still reported


def test_calibration_passes_without_a_reference(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "SUBSET-MASK", tmp_path)
    outcome = _check(folder, fixture_dir, "SUBSET-MASK", ref=None, calibration=True)
    assert all(outcome.checks.values()), outcome.checks
    assert outcome.facts["subset_digest"] == sc.SUBSET_1K_DIGEST


def test_an_orphan_order_fails_pair_set_but_not_subset_rows(runs, fixture_dir, tmp_path):
    kept = set(
        pq.read_table(runs["SUBSET-MASK"] / "out" / "customers.parquet")["customer_id"].to_pylist()
    )
    outsider = next(
        r for r in pq.read_table(fixture_dir / "orders.parquet").to_pylist()
        if r["customer_id"] not in kept
    )  # fmt: skip

    def add_orphan(t):
        row = t.slice(0, 1).to_pylist()[0] | {
            "order_id": outsider["order_id"],
            "customer_id": outsider["customer_id"],
        }
        return pa.concat_tables([t, pa.Table.from_pylist([row], schema=t.schema)])

    folder = _copy(runs, "SUBSET-MASK", tmp_path)
    _edit(folder, "orders", add_orphan)
    outcome = _check(folder, fixture_dir, "SUBSET-MASK")
    assert outcome.checks["pair_set"] is False and outcome.checks["subset_rows"] is True


def test_a_duplicated_parent_row_fails_subset_rows(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "SUBSET-MASK", tmp_path)
    _edit(folder, "customers", lambda t: pa.concat_tables([t, t.slice(0, 1)]))
    assert _check(folder, fixture_dir, "SUBSET-MASK").checks["subset_rows"] is False


def test_the_subset_checks_are_false_when_their_files_are_gone(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "SUBSET-MASK", tmp_path)
    (folder / "out" / "orders.parquet").unlink()
    outcome = _check(folder, fixture_dir, "SUBSET-MASK")
    assert outcome.checks["pair_set"] is False


def test_the_subset_options_are_ignored_by_other_scenarios(runs, fixture_dir, tmp_path):
    folder = _copy(runs, "MASK", tmp_path)
    guard = g.make_check("MASK", subset_reference="a" * 64, calibration=True)
    outcome = guard(folder, _context(folder, fixture_dir, "MASK"))
    assert set(outcome.checks) == OWNED["MASK"] and "subset_digest" not in outcome.facts
