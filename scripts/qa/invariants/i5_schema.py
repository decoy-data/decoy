"""I5: column names, order and types of each output match what the docs say for the strategy.

The caller supplies the expected `(name, type)` pairs from the pipeline config and the strategy
docs; this module compares them to what the output file carries. Types are compared as given, so a
reader that sees `int64` and a docs table that says `integer` must agree on one spelling first.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from scripts.qa.invariants import Violation

Columns = Sequence[tuple[str, str]]


def kind_of(values: Sequence[object]) -> str:
    """What the non-null cells of a text column all look like. A CSV file has no other type."""
    shapes = {
        "date": r"\d{4}-\d\d-\d\d",
        "datetime": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",
        "number": r"-?\d+(\.\d+)?",
    }
    cells = [str(v) for v in values if v is not None]
    if not cells:
        return "empty"
    return next((k for k, p in shapes.items() if all(re.fullmatch(p, c) for c in cells)), "text")


def check_schema(table: str, expected: Columns, actual: Columns) -> list[Violation]:
    found = []
    want, have = [n for n, _ in expected], [n for n, _ in actual]
    if sorted(want) != sorted(have):
        found.append(Violation("I5", "output-data-files", f"{table}/-/-", "names"))
    elif want != have:
        found.append(Violation("I5", "output-data-files", f"{table}/-/-", "order"))
    types = dict(actual)
    for name, kind in expected:
        if name in types and types[name] != kind:
            found.append(Violation("I5", "output-data-files", f"{table}/{name}/-", "type"))
    return found
