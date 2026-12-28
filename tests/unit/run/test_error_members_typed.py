"""Each run error member is typed by its producer: schema words show, operand names do not."""

from __future__ import annotations

import pytest

from decoy import operands
from decoy.cli.run._error_members import notify_member, reason_member
from decoy.cli.run._pre_scan import pre_scan_member, pre_scan_record
from decoy.ui import checks
from decoy.ui.output import plain_record, rendered_context, typed_record

MARKER = "f31marker"


@pytest.fixture
def scope():
    with operands.operand_scope():
        # An ordinary file name whose stem is a schema word, and a marker-named file.
        operands.record("failed.yaml", operands.Source.COMMAND_LINE)
        operands.record(f"{MARKER}.csv", operands.Source.COMMAND_LINE)
        yield


def _verdict(table: str):
    """The engine's own verdict, not a stand-in: its fields are what the producer reads."""
    from decoy_engine.profiling import PreScanVerdict
    from decoy_engine.profiling.pre_scan import PreScanFinding

    return PreScanVerdict(
        "failed", (PreScanFinding(table, "c", ("regex",), False),), 0, ("regex",), (table, "orders")
    )


def test_a_status_word_equal_to_an_operand_stem_still_shows(scope) -> None:
    verdict = _verdict(MARKER)
    shown = rendered_context(typed_record(pre_scan_record(verdict)))
    assert shown["status"] == "failed"
    assert shown["tables_scanned"] == ["<withheld>", "orders"]
    assert shown["findings"][0]["table"] == "<withheld>"
    # The ordinary document projects the same record and keeps every value.
    assert pre_scan_member(verdict) == {
        "status": "failed",
        "detectors": ["regex"],
        "tables_scanned": [MARKER, "orders"],
        "findings": [{"table": MARKER, "column": "c", "sources": ["regex"], "partial": False}],
    }


def test_a_plain_mapping_is_not_a_record(scope) -> None:
    with pytest.raises(TypeError):
        typed_record({"status": "failed"})  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        plain_record({"status": "failed"})  # type: ignore[arg-type]


def test_the_reason_member_keeps_registry_words_and_versions(scope) -> None:
    from decoy_engine import ReasonRecord, reasons

    record = ReasonRecord.for_reason(reasons.decoy.DELIVERY_WITHHELD)
    payload = record.to_payload()
    shown = rendered_context(reason_member(record))
    for field in ("schema_version", "registry_version", "namespace", "code", "severity"):
        assert shown[field] == payload[field]


@pytest.mark.parametrize(
    ("ref", "shown"),
    [
        ("patients", "patients"),
        ("patients.dob", "patients.dob"),
        (f"{MARKER}.dob", "<withheld>.dob"),
        ("patients.555-01 0199", "patients.<withheld>"),
        ("a.b.c", "<withheld>"),
    ],
)
def test_an_object_reference_takes_the_name_rule_for_each_part(scope, ref: str, shown: str) -> None:
    from decoy._safe_messages import ref_text, render

    assert render(ref_text(ref)) == shown


def test_the_hint_names_the_column_an_engine_error_carries(scope) -> None:
    from decoy._safe_messages import render
    from decoy.cli.run._errors import _column_hint

    error = ValueError("cell text")
    assert _column_hint(error) is None
    error.table, error.column = MARKER, "dob"  # type: ignore[attr-defined]
    hint = _column_hint(error)
    assert hint is not None
    assert render(hint) == "the run stopped at column dob of table <withheld>."


def test_validation_names_take_the_name_rule(scope) -> None:
    metrics = {
        "validation": {
            "validators": {
                "passed": False,
                "results": [
                    {
                        "validator": "not_null",
                        "entry_index": 0,
                        "status": "failed",
                        "checked": [[MARKER, "id"]],
                        "skipped": [],
                        "failing_row_count": 2,
                    }
                ],
            }
        }
    }
    record = checks.member_record(metrics)
    assert record is not None
    shown = rendered_context(typed_record(record))
    result = shown["results"][0]
    assert result["status"] == "failed" and result["failing_row_count"] == 2
    assert result["checked"] == [{"table": "<withheld>", "column": "id"}]
    # The same record is the ordinary member: names and words as written.
    assert checks.member(metrics)["results"][0]["checked"] == [{"table": MARKER, "column": "id"}]


def test_a_notify_entry_has_kind_and_outcome_only(scope) -> None:
    entries = notify_member([{"kind": "webhook", "delivered": False, "target_host": MARKER}])
    assert [rendered_context(e) for e in entries] == [{"kind": "webhook", "delivered": False}]


def test_the_post_scan_record_projects_both_ways_and_drops_an_unpublished_report(scope) -> None:
    from decoy.cli.io import post_scan_members, post_scan_record

    report = {
        "detectors": [{"source": "ner", "model": {"id": MARKER, "version": "3.8.0"}}],
        "pass_count": 1,
        "warning_count": 2,
        "fail_count": 3,
        "error_count": 0,
    }
    shown = rendered_context(typed_record(post_scan_record(report, None, restricted=True)))
    assert shown["counts"] == {"pass": 1, "warning": 2, "fail": 3, "error": 0}
    # A detector id is a schema word the producer read, not an operand name.
    assert shown["detectors"] == [{"source": "ner", "model_id": MARKER, "model_version": "3.8.0"}]
    assert shown["report"] is None and "report_location" not in shown
    ordinary = post_scan_members(report, None, restricted=True)["post_scan"]
    assert ordinary["counts"] == shown["counts"] and ordinary["report"] is None
