"""`decoy_scaffold`: the header, the converter's program and the mark-count check.

INIT-SCAN-SCAFFOLD C5a, the AT-C5u cells: one per mark rule, each ending in the loader's own
count of `?` marks over the full text, header included. Mutations are named in each docstring
and were run by hand.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy._config_file import load_pipeline
from decoy.cli.lang import decoy_scaffold
from decoy.cli.lang._scaffold import expected_marks
from decoy.cli.project import ScaffoldError
from decoy.lang import compile_text

_HEADER = ["# Written by a test.", "# Second line."]

_SHOP = """decoy 1

pipeline shop {
  seed 7

  mask customers from csv("customers.csv", header: true) to csv("out/customers.csv") {
    customer_id : hash in customer_identity
    {first_name, last_name, email} : faker(composite_name_email)
  }

  mask orders from csv("orders.csv", header: true) to csv("out/orders.csv") {
    order_id : hash in order_identity
    customer_id <- customers.customer_id orphans preserve
    keep total
  }
}
"""


def _config() -> dict:
    return compile_text(_SHOP).config


def _marks(text: str) -> int:
    return len(load_pipeline(Path("x.decoy"), text=text).unreviewed)


def test_a_plain_reviewed_column_is_one_mark() -> None:
    """M-C5u counts review keys instead of mark-able statements."""
    review = {("customers", "customer_id"): "n", ("orders", "total"): "n"}

    text = decoy_scaffold(_config(), review, header=_HEADER)

    assert _marks(text) == expected_marks(_config(), review) == 2
    assert text.startswith("\n".join(_HEADER) + "\n")


def test_reviewed_members_of_one_group_are_one_mark() -> None:
    review = {("customers", "first_name"): "a", ("customers", "email"): "b"}

    text = decoy_scaffold(_config(), review, header=_HEADER)

    assert _marks(text) == expected_marks(_config(), review) == 1


def test_a_table_note_is_no_mark() -> None:
    """M-C5u2 drops table-level notes."""
    review = {("orders", ""): "the whole table"}

    text = decoy_scaffold(_config(), review, header=_HEADER)

    assert _marks(text) == expected_marks(_config(), review) == 0
    assert "# the whole table" in text and "REVIEW:" not in text


def test_a_review_key_on_a_link_child_writes_nothing() -> None:
    with pytest.raises(ScaffoldError) as caught:
        decoy_scaffold(_config(), {("orders", "customer_id"): "x"}, header=_HEADER)

    assert caught.value.internal
    assert "customer_id" not in str(caught.value)


def test_no_review_gives_no_mark() -> None:
    assert _marks(decoy_scaffold(_config(), {}, header=_HEADER)) == 0


@pytest.mark.parametrize("line", ["not a comment", "# two\nlines", "#" + chr(0x2028) + "sep"])
def test_a_header_line_that_is_not_one_comment_line_is_refused(line: str) -> None:
    with pytest.raises(ScaffoldError):
        decoy_scaffold(_config(), {}, header=[line])


def test_a_header_that_changes_the_mark_count_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check reads the full text: a converter that drops the marks cannot pass it."""
    import decoy.lang

    real = decoy.lang.convert_config
    monkeypatch.setattr("decoy.lang.convert_config", lambda config, *, review=None: real(config))

    with pytest.raises(ScaffoldError) as caught:
        decoy_scaffold(_config(), {("orders", "total"): "x"}, header=_HEADER)

    assert caught.value.internal and "review marks" in str(caught.value)
