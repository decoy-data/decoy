"""The warning sentences the run summary and `report fidelity` share (GEN-CLI C1)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from decoy_engine import QualityWarning

from decoy.ui.summary import (
    report_warning_records,
    warning_lines,
    warning_record,
    warning_records,
)

_DETAIL = {
    "table": "orders",
    "snapshot_index": 0,
    "overall_score": 0.42,
    "threshold": 0.8,
    "trigger": "overall",
    "worst_columns": ["start_date=0.39", "age=0.5"],
    "below_columns": ["start_date=0.39"],
}


def _engine(**overrides: object) -> QualityWarning:
    return QualityWarning(
        code="generation_fidelity_below_threshold",
        provider="statistical",
        detail={**_DETAIL, **overrides},
    )


def _orphans(rows: int, note: str | None = None) -> QualityWarning:
    detail: dict[str, object] = {
        "parent_table": "customers",
        "parent_columns": "id",
        "child_table": "orders",
        "child_columns": "customer_id",
        "orphan_rows": rows,
    }
    if note:
        detail["note"] = note
    return QualityWarning(code="orphan_fk", provider="ids", column="customer_id", detail=detail)


def test_orphan_rows_sentence() -> None:
    (rec,) = warning_records([_orphans(4, "these rows keep their original key values")])
    assert rec["message"] == (
        "4 rows in table orders have a customer_id with no matching id in table customers: "
        "these rows keep their original key values."
    )
    assert rec["detail"]["orphan_rows"] == 4


def test_one_orphan_row_without_a_note() -> None:
    (rec,) = warning_records([_orphans(1)])
    assert rec["message"] == (
        "1 row in table orders has a customer_id with no matching id in table customers."
    )


def test_overall_trigger_sentence() -> None:
    (rec,) = warning_records([_engine()])
    assert warning_lines([rec]) == [
        "table orders: fidelity 0.42 is below fidelity_warn_threshold 0.80; lowest: start_date 0.39"
    ]
    assert rec["table"] == "orders" and rec["code"] == "generation_fidelity_below_threshold"


def test_column_trigger_sentence() -> None:
    (rec,) = warning_records(
        [
            _engine(
                table="people",
                trigger="column",
                overall_score=0.861,
                below_columns=["null90=0.096"],
            )
        ]
    )
    assert rec["message"] == (
        "table people: column null90 scores 0.10, below fidelity_warn_threshold 0.80 (overall 0.86)"
    )


def test_unknown_engine_code_prints_code_and_detail() -> None:
    w = QualityWarning(code="pool_fallback", provider="p", column="c", detail={"rows": 3})
    (rec,) = warning_records([w])
    assert rec["message"] == "pool_fallback (column c): rows=3"


def test_cli_warning_follows_the_engine_warnings() -> None:
    recs = warning_records([_engine()], [{"code": "seed_ignored_with_master_key"}])
    assert [r["code"] for r in recs] == [
        "generation_fidelity_below_threshold",
        "seed_ignored_with_master_key",
    ]
    assert "Masked tables still use the seed." in recs[1]["message"]


def test_report_drift_lines_one_per_column() -> None:
    recs = report_warning_records(
        [
            {
                "source": "diagnostic",
                "code": "null_drift",
                "detail": {
                    "threshold_pp": 10.0,
                    "drifted": [
                        {"column": "a", "source_null_pct": 90.0, "output_null_pct": 0.0},
                        {"column": "b", "source_null_pct": 50.0, "output_null_pct": 5.0},
                    ],
                },
            },
            {"source": "fidelity", "code": "no_comparable_columns", "detail": {}},
        ]
    )
    assert warning_lines(recs) == [
        "column a: 90.0% empty in the source, 0.0% in the output (limit 10 points)",
        "column b: 50.0% empty in the source, 5.0% in the output (limit 10 points)",
        "no_comparable_columns",
    ]


def test_huge_dict_detail_stays_short_in_human_line_and_whole_in_json() -> None:
    big = {f"row{i}": i for i in range(10_000)}
    # QualityWarning refuses a dict detail since engine 0.28.0; the CLI still prints other
    # warning-shaped records, so keep proving the human line stays short for one.
    w = SimpleNamespace(code="pool_fallback", provider="p", column="c", detail={"by_row": big})
    (rec,) = warning_records([w])
    assert rec["message"] == "pool_fallback (column c): by_row=<10000 entries>"
    assert len(rec["message"]) < 200
    assert len(rec["detail"]["by_row"]) == 10_000


def test_has_kind_counts_a_mask_table_with_empty_columns() -> None:
    from decoy.cli.run import _has_kind

    assert _has_kind({"tables": [{"name": "t", "columns": []}]}, "columns")
    assert not _has_kind(
        {"tables": [{"name": "t", "generate_columns": [{"name": "a"}]}]}, "columns"
    )
    assert not _has_kind({"tables": [{"name": "t", "generate_columns": []}]}, "generate_columns")
    assert not _has_kind(None, "columns")


def _joint_cap(**overrides: object) -> str:
    detail = {
        "columns": ["kid", "parent"],
        "cell_count": 36,
        "cells_kept": 22,
        "cap_dropped": 11,
        "policy_dropped": 3,
        "other_count": 400,
        **overrides,
    }
    return str(warning_record("fit_joint_cells_truncated", detail=detail)["message"])


def test_joint_cap_line_keeps_policy_drops_apart_from_the_cap_advice() -> None:
    line = _joint_cap()
    assert line.startswith("joint kid x parent: 36 combinations, 22 kept; 11 dropped by the cell")
    assert "3 more were left out by the value policy" in line
    assert line.endswith("Raise --joint-max-cells (at most 1000) to keep the 11.")


def test_joint_cap_line_without_policy_drops_says_nothing_of_policy() -> None:
    line = _joint_cap(cells_kept=25, policy_dropped=0, other_count=366)
    assert "value policy" not in line
    assert "366 rows in all fall outside the kept ones" in line


def _parent_unseen(**overrides: object) -> str:
    detail = {
        "column": "kid",
        "condition_on": "parent",
        "rows": 40,
        "rows_total": 6000,
        "rows_null_parent": 0,
        "parent_values": 3,
        **overrides,
    }
    record = warning_record("generation_condition_parent_unseen", table="t", detail=detail)
    return str(record["message"])


def test_parent_unseen_line_counts_exactly_when_not_capped() -> None:
    line = _parent_unseen()
    assert "had one of 3 parent values" in line
    assert "at least" not in line


def test_parent_unseen_line_says_at_least_when_the_count_was_capped() -> None:
    line = _parent_unseen(parent_values_capped=True)
    assert "had at least 3 parent values" in line
    assert "one of" not in line


def test_gof_unavailable_line_names_column_metric_and_reason() -> None:
    """24zv: the line fills in the real column, metric and reason, never the key names."""
    recs = report_warning_records(
        [
            {
                "source": "fidelity",
                "code": "gof_unavailable",
                "detail": {"column": "age", "metric": "ks", "reason": "zero_mass"},
            },
            {
                "source": "fidelity",
                "code": "gof_unavailable",
                "detail": {
                    "column": "state",
                    "metric": "chi_cramers_v",
                    "reason": "insufficient_identifiable_support",
                },
            },
        ]
    )
    lines = warning_lines(recs)
    assert lines == [
        "column age: ks goodness-of-fit unavailable (zero_mass)",
        "column state: chi_cramers_v goodness-of-fit unavailable "
        "(insufficient_identifiable_support)",
    ]
    assert all("(column, metric, reason)" not in line for line in lines)
    assert [r["column"] for r in recs] == ["age", "state"]


def test_gof_unavailable_without_detail_stays_readable() -> None:
    lines = warning_lines(
        report_warning_records([{"source": "fidelity", "code": "gof_unavailable", "detail": {}}])
    )
    assert lines == ["gof_unavailable"]


@pytest.mark.parametrize(
    ("rows", "subject", "verb"), [(12, "12 rows", "have"), (1, "1 row", "has")]
)
def test_empty_group_value_warning_is_a_sentence(rows: int, subject: str, verb: str):
    (rec,) = warning_records(
        [
            SimpleNamespace(
                code="date_shift_group_value_empty",
                column="visit",
                detail={"table": "patients", "group_by": "mrn", "rows": rows},
            )
        ]
    )
    assert rec["message"] == (
        f"{subject} in table patients {verb} no value in mrn, so column visit cannot shift there "
        "with a group. A date that does shift there uses its own value. Fill in mrn and run again."
    )


@pytest.mark.parametrize(("rows", "subject"), [(12, "12 cells"), (1, "1 cell")])
def test_unreadable_zip_warning_is_a_sentence(rows: int, subject: str):
    (rec,) = warning_records(
        [
            SimpleNamespace(
                code="geo_generalize_zip_unreadable",
                column="zip",
                detail={"table": "patients", "rows": rows},
            )
        ]
    )
    verb = "is" if rows == 1 else "are"
    assert rec["message"] == (
        f"{subject} in patients.zip {verb} not a 5 or 9 digit ZIP code and came out empty. "
        "To keep them, store the ZIP codes as text with all their digits and run again."
    )


def test_short_span_line_shows_the_detectors_once_and_keeps_the_counts_in_json() -> None:
    detail = {
        "policy": "redact",
        "spans.email": 2,
        "spans.phone": 1,
        "by_detector": "email=2, phone=1",
        "total": 3,
    }
    record = warning_record("text_mask_sub_floor_span_handled", column="notes", detail=detail)
    line = str(record["message"])
    assert "by_detector=email=2, phone=1" in line and "total=3" in line
    assert "spans." not in line
    assert record["detail"] == detail
