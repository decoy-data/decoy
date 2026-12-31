"""`as text` is offered only where the engine takes a string column: asked for every strategy.

The language decides from the catalog alone. This asks the engine's own contract, so a catalog
or engine change that lets the two part ways turns red.
"""

from __future__ import annotations

from decoy_engine import strategy_catalog
from decoy_engine.plan._checks_declared_casting import strategy_output_logical

from decoy.lang._shapes import admits


def test_the_language_offers_text_only_where_the_engine_takes_it() -> None:
    rows = list(strategy_catalog())
    assert len(rows) > 20, "the catalog lost its strategies"
    for info in rows:
        engine = strategy_output_logical(info.name, info.example_options, "string") is not None
        language = admits("text", info.name)
        assert engine or not language, f"{info.name}: the engine refuses a string column"
        # A strategy the engine takes is refused only where it has an `as` of its own.
        own = info.shape is not None and info.shape.declaration is not None
        assert language or not engine or own, f"{info.name}: `as text` is missing"
