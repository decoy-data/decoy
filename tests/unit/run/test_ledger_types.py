"""The publication ledger holds typed entries only: a path alone, or a path with a claim, is refused.

Rules consulted: universal, testing, cross-cutting-concerns.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy import operands
from decoy.cli.io import Ledger
from decoy.cli.io import PublishedOutput as LocalOutput


def test_an_entry_without_a_public_location_is_refused() -> None:
    with pytest.raises(TypeError):
        LocalOutput(Path("/x/out.csv"), "/x")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        LocalOutput(Path("/x/out.csv"), {"kind": "out_dir"})  # type: ignore[arg-type]


def test_the_ledger_refuses_a_plain_path_and_bulk_fills() -> None:
    ledger = Ledger()
    with pytest.raises(TypeError):
        ledger["t"] = Path("/x/out.csv")  # type: ignore[assignment]
    with pytest.raises(TypeError):
        ledger.update({"t": Path("/x/out.csv")})
    with pytest.raises(TypeError):
        ledger.setdefault("t", Path("/x/out.csv"))  # type: ignore[arg-type]
    assert dict(ledger) == {}


def test_a_typed_entry_is_kept_with_its_lookup() -> None:
    ledger = Ledger()
    where = operands.target(operands.owned("orders"), "declared_target")
    ledger["orders"] = LocalOutput(Path("/x/out.csv"), where)
    assert ledger["orders"].location.lookup() == {
        "kind": "target",
        "table": "orders",
        "root": "declared_target",
    }
