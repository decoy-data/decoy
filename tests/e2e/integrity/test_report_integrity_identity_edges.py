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


def test_the_rate_counts_every_output_cell_that_holds_a_value() -> None:
    columns = [{"name": "a", "strategy": "redact"}]

    (found,) = _run(columns, {"a": ["alpha", "beta", "gamma"]}, {"a": ["alpha", "REDACTED"]})

    assert found["source_identity_rate"] == 0.5


@pytest.mark.parametrize("strategy", ["faker", "inherited_name"])
def test_a_composite_column_is_compared_whatever_its_strategy_text(strategy: str) -> None:
    columns = [
        {
            "name": name,
            "strategy": strategy if name == "first" else "faker",
            "provider": "composite_name_email",
            "coherent_with": [other for other in ("first", "last") if other != name],
        }
        for name in ("first", "last")
    ]

    found = _run(columns, {"first": ["north7"]}, {"first": ["north7"]})

    assert [f["severity"] for f in found] == ["warning"]
    assert found[0]["configured_strategy"] == ("faker" if strategy == "faker" else "composite")


def _edge(parent: str, column: str, child: str, child_column: str) -> dict:
    return {
        "parent": {"table": parent, "columns": [column]},
        "children": [{"table": child, "columns": [child_column]}],
    }


@pytest.mark.parametrize(
    "relationships",
    [
        [_edge("a", "id", "child", "pid"), _edge("b", "id", "child", "pid")],
        [_edge("mid", "id", "child", "pid"), _edge("a", "id", "mid", "id")],
    ],
    ids=["two_parents", "chain"],
)
def test_an_fk_child_with_any_masking_ancestor_is_compared(relationships: list) -> None:
    strategies = {"child": "hash", "a": "hash", "b": "passthrough", "mid": "from_parent"}
    config = {
        "tables": [
            {"name": name, "columns": [{"name": "pid" if name == "child" else "id", "strategy": s}]}
            for name, s in strategies.items()
        ],
        "relationships": relationships,
    }

    found = source_identity_findings({"pid": ["north7"]}, {"pid": ["north7"]}, "child", config, [])

    assert [(f["configured_strategy"], f["severity"]) for f in found] == [("hash", "warning")]
