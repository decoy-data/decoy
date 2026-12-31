"""`as text` is offered only where the engine takes a string column: asked for every strategy.

The language decides from the catalog alone. This asks the engine's plan compiler about a complete
config, so a catalog or engine change that lets the two part ways turns red.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import PlanCompileError, reasons, run_config_only_checks, strategy_catalog

from decoy.lang._shapes import admits

# The least each strategy needs to compile: its options, or keys of the column itself. A strategy
# that is new to the catalog has to be added here.
_COLUMN: dict[str, dict[str, Any]] = {
    "bucket_perturb": {"provider_config": {"width": 5}},
    "bucketize": {"provider_config": {"width": 5}},
    "categorical": {"provider_config": {"categories": ["a", "b"], "weights": [1, 1]}},
    "code_set": {"provider_config": {"code_set": "icd10"}},
    "date_shift": {"provider_config": {"date_format": "%Y-%m-%d", "min_days": 1, "max_days": 2}},
    "derived": {"provider_config": {"expression": "w"}},
    "derived_aggregate": {"provider_config": {"op": "count", "column": "w"}},
    "faker": {"provider": "person_email"},
    "formula": {"provider_config": {"formula": "value"}},
    "fpe": {},
    "geo_generalize": {"provider_config": {"type": "zip", "cascade": ["zip3", "suppress"]}},
    "group_key": {"provider_config": {"group_by": "w"}},
    "grouped_series": {"provider_config": {"group_by": "w", "order_by": "x"}},
    "hash": {},
    "joint_mask": {
        "provider_config": {"columns": ["v", "w"], "reference": "customer:r.csv", "key_by": "x"}
    },
    "nested": {"provider_config": {"target": "$.a", "strategy": "redact"}},
    "passthrough": {},
    "redact": {},
    "shuffle": {},
    "text_mask": {},
    "text_redact": {},
    "tokenize": {},
    "top_code": {"provider_config": {"cap": 89, "over_label": "90+"}},
    "truncate": {"provider_config": {"length": 3}},
    "windowed_date": {"provider_config": {"anchor": "w", "min_days": 1, "max_days": 2}},
}
# The two ways the engine says that a strategy does not take a column declared as a string.
_REFUSES_TEXT = (
    reasons.plan.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
    reasons.plan.COLUMN_SHAPE_REQUIRED,
)
# `date_shift` names its own date format, which a declared column may not repeat.
_ALSO_REFUSES = {"date_shift": reasons.plan.DECLARED_CAST_CONTRACT_INVALID}


def _engine_takes_text(strategy: str) -> bool:
    column = {
        "name": "v",
        "strategy": strategy,
        "namespace": "ns",
        "logical_type": "string",
        "parse_format": {"id": "string/exact/v1"},
        **_COLUMN[strategy],
    }
    siblings = [{"name": name, "strategy": "passthrough"} for name in ("w", "x")]
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": {"type": "file", "format": "csv", "path": "in.csv", "has_header": True}},
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
        "tables": [{"name": "t", "columns": [column, *siblings]}],
    }
    try:
        run_config_only_checks(config)
    except PlanCompileError as refused:
        if refused.code not in (*_REFUSES_TEXT, _ALSO_REFUSES.get(strategy)):
            raise
        return False
    return True


def test_the_language_offers_text_only_where_the_engine_takes_it() -> None:
    rows = list(strategy_catalog())
    assert {info.name for info in rows} == set(_COLUMN)
    for info in rows:
        engine = _engine_takes_text(info.name)
        language = admits("text", info.name)
        assert engine or not language, f"{info.name}: the engine refuses a string column"
        # A strategy the engine takes is refused only where it has an `as` of its own.
        own = info.shape is not None and info.shape.declaration is not None
        assert language or not engine or own, f"{info.name}: `as text` is missing"
