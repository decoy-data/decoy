"""AC1a L1 to L3: the four mint functions (`decoy._safe_slots`)."""

from __future__ import annotations

import subprocess
import sys

import pytest
from decoy_engine.safe_output import (
    WITHHELD,
    SafeCount,
    SafeName,
    SafePath,
    SafeText,
    strict_checks,
)

from decoy._config_file import ConfigFileError
from decoy._safe_slots import class_label, count_slot, name_slot, path_slot, token_slot

_FRESH = """
import sys
import decoy.__main__
assert "decoy_engine" not in sys.modules, "importing the CLI loaded the engine"
from decoy._safe_slots import name_slot, count_slot
from decoy_engine._safe_text import _mint
assert _mint.registered_keys() == frozenset(), "registered before the first mint"
assert type(name_slot("orders")).__name__ == "SafeName"
first = _mint.registered_keys()
assert len(first) == 5, first
assert type(count_slot(3)).__name__ == "SafeCount"
assert _mint.registered_keys() == first
print("OK")
"""


def test_l1_the_engine_loads_at_the_first_mint_and_registration_is_once() -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FRESH], capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout.strip()) == (0, "OK"), done.stderr


def test_l2_a_plain_name_and_count_and_path_mint() -> None:
    assert type(name_slot("orders")) is SafeName
    assert type(count_slot(12)) is SafeCount
    assert type(class_label(ConfigFileError)) is SafeName
    path = path_slot("./data//missing.csv")
    assert type(path) is SafePath
    assert str(path) == "./data//missing.csv"


@pytest.mark.parametrize(
    "mint, value",
    [
        (token_slot, "a/b"),
        (token_slot, "https://user:pw@host/x"),
        (path_slot, "https://user:pw@host/x.csv"),
        (path_slot, "s3://bucket/key"),
        (count_slot, True),
        (count_slot, -1),
        (class_label, ValueError),
    ],
)
def test_l2_a_refused_mint_is_withheld_and_raises_when_strict(mint, value) -> None:
    assert mint(value) is WITHHELD
    with strict_checks(), pytest.raises(TypeError):
        mint(value)


@pytest.mark.parametrize("value", ["a/b", "https://user:pw@host/x", "a.b", "Bearer x y", "1abc"])
def test_l2_name_slot_withholds_by_the_display_rule_and_never_raises_when_strict(
    value: str,
) -> None:
    """`name_slot` applies the one display rule first, so a refusal is not a mint failure."""
    assert name_slot(value) is WITHHELD
    with strict_checks():
        assert name_slot(value) is WITHHELD


def test_l2_a_refused_slot_prints_withheld_in_a_template() -> None:
    text = SafeText.literal_template("table {t} failed", names={"t": name_slot("a/b")})
    assert str(text) == "table <withheld> failed"


def test_l3_a_function_that_is_not_listed_cannot_mint() -> None:
    name_slot("warm")  # registers the listed set first

    def unlisted() -> object:
        return SafeName.identifier("x")

    assert unlisted() is WITHHELD
