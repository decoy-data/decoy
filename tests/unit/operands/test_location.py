"""`PublicLocation` is a closed lookup: factories mint it, its text forms show the kind only."""

from __future__ import annotations

import pickle

import pytest

from decoy import operands


def test_a_default_report_lookup_has_only_closed_fields() -> None:
    where = operands.default_report(operands.owned("orders"), "out_dir")
    assert where.lookup() == {"kind": "default_report", "table": "orders", "root": "out_dir"}


def test_the_text_forms_show_the_kind_only() -> None:
    where = operands.strict_report(operands.owned("20261220T010203-ab12"))
    assert str(where) == repr(where) == "<location strict_report>"
    assert "20261220" not in f"{where!r} {where}"
    assert pickle.loads(pickle.dumps(where)) == "<location strict_report>"


def test_no_constructor_takes_a_path_and_a_claim() -> None:
    with pytest.raises(TypeError):
        operands.PublicLocation("out_dir", {"path": "/tmp/x"})
    with pytest.raises(TypeError):
        operands.PublicLocation("out_dir", {}, key=object())


def test_a_part_must_be_source_owned_and_a_root_closed() -> None:
    with pytest.raises(TypeError):
        operands.default_report("orders", "out_dir")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        operands.run_folder("2026")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        operands.default_report(operands.owned("orders"), "layout")


@pytest.mark.parametrize(
    "factory", [operands.integrity_out, operands.result_file, operands.out_dir]
)
def test_flag_roots_carry_no_parts(factory) -> None:  # type: ignore[no-untyped-def]
    assert list(factory().lookup()) == ["kind"]
