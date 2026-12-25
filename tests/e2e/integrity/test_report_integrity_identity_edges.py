"""The source comparison follows what the run does with a column, not only its `strategy` text.

A report names only a registered strategy, because `strategy` is an open string that can hold
anything. An FK child is masked by its parent's strategy. `redact_with: null` exempts no text,
and a dropped row does not hide a source cell left under `redact`.

Mutations: dropping the registry filter, the parent lookup, the null case or the unaligned
count turns its test red.
"""

from __future__ import annotations

import pytest

from decoy.cli.report._identity import source_identity_findings


def _run(columns, source, masked, table: str = "t", **config):
    cfg = {"tables": [{"name": table, "columns": columns}], **config}
    return source_identity_findings(source, masked, table, cfg, [])


def test_a_strategy_text_that_is_not_registered_is_never_reported() -> None:
    columns = [{"name": "a", "strategy": "postgres://demo:CANARY@host/db"}]

    assert _run(columns, {"a": ["x", "y"]}, {"a": ["x", "z"]}) == []


@pytest.mark.parametrize("parent_strategy", ["passthrough", "hash"])
def test_an_fk_child_is_judged_by_its_parent(parent_strategy: str) -> None:
    config = {
        "tables": [
            {"name": "child", "columns": [{"name": "pid", "strategy": "redact"}]},
            {"name": "parent", "columns": [{"name": "id", "strategy": parent_strategy}]},
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["pid"]}],
            }
        ],
    }

    found = source_identity_findings({"pid": ["blue"]}, {"pid": ["blue"]}, "child", config, [])

    assert [(f["configured_strategy"], f["severity"]) for f in found] == (
        [] if parent_strategy == "passthrough" else [("hash", "warning")]
    )


def test_a_null_redaction_exempts_no_source_text() -> None:
    columns = [{"name": "a", "strategy": "redact", "provider_config": {"redact_with": None}}]

    (found,) = _run(columns, {"a": ["REDACTED", "west"]}, {"a": ["REDACTED", None]})

    assert found["severity"] == "fail"


def test_a_dropped_row_does_not_hide_a_redacted_source_cell() -> None:
    columns = [{"name": "a", "strategy": "redact"}]

    (found,) = _run(columns, {"a": ["alpha", "beta", "gamma"]}, {"a": ["alpha", "REDACTED"]})

    assert (found["severity"], found["sample_match_count"]) == ("fail", 1)
    assert "alpha" not in str(found)


def test_a_dropped_row_under_another_strategy_is_not_compared() -> None:
    columns = [{"name": "a", "strategy": "shuffle"}]

    assert _run(columns, {"a": ["alpha", "beta"]}, {"a": ["alpha"]}) == []
