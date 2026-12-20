"""Each run error member is typed by its producer: schema words show, operand names do not."""

from __future__ import annotations

import pytest

from decoy import operands
from decoy.cli.run._error_members import (
    notify_member,
    pre_scan_failure_member,
    reason_member,
    validation_member,
)
from decoy.ui.output import rendered_context

MARKER = "f31marker"


@pytest.fixture
def scope():
    with operands.operand_scope():
        # An ordinary file name whose stem is a schema word, and a marker-named file.
        operands.record("failed.yaml", operands.Source.COMMAND_LINE)
        operands.record(f"{MARKER}.csv", operands.Source.COMMAND_LINE)
        yield


def test_a_status_word_equal_to_an_operand_stem_still_shows(scope) -> None:
    view = {
        "status": "failed",
        "detectors": ["regex"],
        "tables_scanned": [MARKER, "orders"],
        "findings": [{"table": MARKER, "column": "c", "sources": ["regex"], "partial": False}],
    }
    shown = rendered_context(pre_scan_failure_member(view))
    assert shown["status"] == "failed"
    assert shown["tables_scanned"] == ["<withheld>", "orders"]
    assert shown["findings"][0]["table"] == "<withheld>"


def test_the_reason_member_keeps_registry_words_and_versions(scope) -> None:
    from decoy_engine import ReasonRecord, reasons

    record = ReasonRecord.for_reason(reasons.decoy.DELIVERY_WITHHELD)
    payload = record.to_payload()
    shown = rendered_context(reason_member(record))
    for field in ("schema_version", "registry_version", "namespace", "code", "severity"):
        assert shown[field] == payload[field]


def test_validation_names_take_the_name_rule(scope) -> None:
    checks = {
        "passed": False,
        "results": [
            {
                "validator": "not_null",
                "entry_index": 0,
                "status": "failed",
                "checked": [{"table": MARKER, "column": "id"}],
                "skipped": [],
                "failing_row_count": 2,
            }
        ],
        "warnings": [],
    }
    shown = rendered_context(validation_member(checks))
    result = shown["results"][0]
    assert result["status"] == "failed" and result["failing_row_count"] == 2
    assert result["checked"] == [{"table": "<withheld>", "column": "id"}]


def test_a_notify_entry_has_kind_and_outcome_only(scope) -> None:
    entries = notify_member([{"kind": "webhook", "delivered": False, "target_host": MARKER}])
    assert [rendered_context(e) for e in entries] == [{"kind": "webhook", "delivered": False}]
