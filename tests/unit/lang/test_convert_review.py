"""`convert_config(review=)`: one statement per reviewed column, a `?` mark and its note beside it.

INIT-SCAN-SCAFFOLD C5a. Covers AT-C5g, AT-C5j and the converter half of AT-C5u. Mutations are
named in each docstring and were run by hand.
"""

from __future__ import annotations

import hashlib
import re

import pytest
import yaml
from tests.unit.lang._twins import TWINS

from decoy.lang import ConvertError, compile_text, convert_config, lower_text
from decoy.lang._codes import CONVERT_REVIEW_MARK
from decoy.templates import get_template, template_names

_FILE = {"type": "file", "format": "parquet", "path": "t.parquet"}


def _config(columns: list[dict]) -> dict:
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": dict(_FILE)},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }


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


def _marks(text: str) -> int:
    return len(lower_text(text).unreviewed)


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines()]


# --- AT-C5j: the review input changes nothing when it is absent or empty -----------------------

# sha256 prefixes of `convert_config` on each bundled template and on its twin, taken on the C5a
# base (before `review` existed). A change to the merge rule or the layout changes a byte.
# hipaa and pci moved once, for COLUMN-SHAPE-RULE C2: a date format prints as `as date(...)`.
# gdpr, hipaa and pci moved once more, for KEY-ONE C3: each now prints its `secret ref(...)` line.
# hipaa moved again (decided 2026-12-26): its three dates are grouped by the patient's mrn.
# hipaa moved once more: its ZIP cascade starts at three digits.
# minimal moved once, for engine 0.28.17: its name and email columns now redact.
_BASE_DIGESTS: dict[str, tuple[str, str]] = {
    "gdpr": ("162fc4f81b7c1eec", "162fc4f81b7c1eec"),
    "generate": ("006528e2ebcfcbca", "006528e2ebcfcbca"),
    "generate-banking": ("c06f46a839472351", "c06f46a839472351"),
    "generate-healthcare": ("3693ed5c0e273dd5", "3693ed5c0e273dd5"),
    "generate-hr": ("1863018f86a001f0", "1863018f86a001f0"),
    "generate-insurance": ("4c93c02e92ff3ae8", "4c93c02e92ff3ae8"),
    "generate-retail": ("580b45f5b9cd558f", "580b45f5b9cd558f"),
    "generate-telecom": ("e37107ee9b7826df", "e37107ee9b7826df"),
    "hipaa": ("af89e475853f2581", "af89e475853f2581"),
    "minimal": ("8fe7dd14305a5433", "8fe7dd14305a5433"),
    "pci": ("d9b4a850c35e7d69", "d9b4a850c35e7d69"),
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@pytest.mark.parametrize("name", sorted(template_names()))
def test_no_review_and_empty_review_are_the_bytes_of_the_base(name: str) -> None:
    """M-C5j stops merging equal treatments for every column."""
    from_template = yaml.safe_load(get_template(name).body)
    from_twin = compile_text((TWINS / f"{name}.decoy").read_text(encoding="utf-8")).config
    pinned = _BASE_DIGESTS[name]
    for config, want in ((from_template, pinned[0]), (from_twin, pinned[1])):
        plain = convert_config(config)
        assert convert_config(config, review={}) == plain
        assert _digest(plain) == want


# --- AT-C5g ------------------------------------------------------------------------------------


def test_reviewed_columns_with_equal_rules_are_not_merged() -> None:
    """M-C5g lets the converter merge reviewed columns with equal treatments."""
    columns = [
        {"name": "a", "strategy": "redact"},
        {"name": "b", "strategy": "redact"},
        {"name": "c", "strategy": "redact"},
    ]
    review = {("t", "a"): "first note", ("t", "b"): "second note"}

    text = convert_config(_config(columns), review=review)
    lines = _lines(text)

    assert "a : redact ?  # first note" in lines
    assert "b : redact ?  # second note" in lines
    assert (
        lines.index("b : redact ?  # second note") == lines.index("a : redact ?  # first note") + 1
    )
    assert "c : redact" in lines  # not reviewed: no mark, no note
    assert _marks(text) == 2


def test_removing_one_mark_leaves_exactly_one() -> None:
    columns = [{"name": "a", "strategy": "redact"}, {"name": "b", "strategy": "redact"}]
    text = convert_config(_config(columns), review={("t", "a"): "x", ("t", "b"): "y"})

    assert _marks(text.replace("a : redact ?", "a : redact")) == 1


def test_reviewed_keep_columns_are_not_merged_either() -> None:
    columns = [
        {"name": "a", "strategy": "passthrough"},
        {"name": "b", "strategy": "passthrough"},
    ]
    text = convert_config(_config(columns), review={("t", "a"): "x", ("t", "b"): "y"})

    lines = _lines(text)
    assert "keep a ?  # x" in lines and "keep b ?  # y" in lines
    assert _marks(text) == 2


def test_a_reviewed_column_next_to_an_unreviewed_one_with_the_same_rule_stays_apart() -> None:
    columns = [{"name": "a", "strategy": "redact"}, {"name": "b", "strategy": "redact"}]
    text = convert_config(_config(columns), review={("t", "b"): "y"})

    lines = _lines(text)
    assert "a : redact" in lines and "b : redact ?  # y" in lines
    assert _marks(text) == 1


# --- AT-C5u: one cell per mark rule ------------------------------------------------------------


def test_a_plain_reviewed_column_gets_one_mark_and_its_note_beside() -> None:
    """M-C5u counts review keys instead of mark-able statements; the note is beside the line,
    two spaces after the mark, and nothing is written above it."""
    config = _config([{"name": "a", "strategy": "redact"}, {"name": "b", "strategy": "hash"}])
    text = convert_config(config, review={("t", "b"): "check the hash"})

    lines = _lines(text)
    at = lines.index("b : hash ?  # check the hash")
    assert not lines[at - 1].startswith("#")
    assert "REVIEW:" not in text
    assert _marks(text) == 1


def test_reviewed_columns_of_one_group_make_one_mark_with_all_notes_above() -> None:
    """A coherent group keeps one note line per reviewed column above it, none beside it."""
    config = compile_text(_SHOP).config
    review = {
        ("customers", "last_name"): "last name note",
        ("customers", "email"): "email note",
    }

    text = convert_config(config, review=review)

    lines = _lines(text)
    group = next(i for i, line in enumerate(lines) if line.startswith("{first_name"))
    assert lines[group].endswith("?")
    assert lines[group - 2 : group] == ["# last name note", "# email note"]
    assert lines[group].endswith(" ?")
    assert "REVIEW:" not in text
    assert _marks(text) == 1


def test_a_table_note_prints_above_the_table_and_makes_no_mark() -> None:
    """M-C5u2 drops table-level notes."""
    config = _config([{"name": "a", "strategy": "redact"}])

    text = convert_config(config, review={("t", ""): "whole table note"})

    lines = _lines(text)
    assert lines[lines.index("# whole table note") + 1].startswith("mask t from")
    assert _marks(text) == 0


def test_a_review_key_on_a_link_child_column_is_refused() -> None:
    config = compile_text(_SHOP).config

    with pytest.raises(ConvertError):
        convert_config(config, review={("orders", "customer_id"): "x"})


@pytest.mark.parametrize("key", [("t", "nope"), ("nope", "a"), ("nope", "")])
def test_a_review_key_that_names_nothing_is_refused(key: tuple[str, str]) -> None:
    config = _config([{"name": "a", "strategy": "redact"}])

    with pytest.raises(ConvertError):
        convert_config(config, review={key: "x"})


@pytest.mark.parametrize("note", ["two\nlines", "carriage\rreturn", "sep" + chr(0x2028) + "arator"])
def test_a_note_that_could_end_its_comment_is_refused(note: str) -> None:
    config = _config([{"name": "a", "strategy": "redact"}])

    with pytest.raises(ConvertError):
        convert_config(config, review={("t", "a"): note})


def test_the_marked_text_is_the_unmarked_text_plus_marks_and_notes() -> None:
    """Review changes nothing about the program: stripping marks and notes gives the base."""
    config = compile_text(_SHOP).config
    review = {("customers", "customer_id"): "n1", ("orders", "total"): "n2"}

    marked = convert_config(config, review=review)

    stripped = "\n".join(re.sub(r" \?  # .*$|  # .*$", "", line) for line in marked.splitlines())
    assert stripped.strip() == convert_config(config).strip()


def test_a_link_child_with_null_keys_still_refuses_its_review_key() -> None:
    """M-C5l checks the raw column, so `provider: None` hides the link child."""
    config = compile_text(_SHOP).config
    child = next(
        c
        for t in config["tables"]
        if t["name"] == "orders"
        for c in t["columns"]
        if c["name"] == "customer_id"
    )
    child["provider"] = None

    with pytest.raises(ConvertError) as caught:
        convert_config(config, review={("orders", "customer_id"): "x"})

    assert caught.value.code is CONVERT_REVIEW_MARK
