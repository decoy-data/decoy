"""`PublicLocation` is a closed lookup: factories mint it, its text forms show the kind only."""

from __future__ import annotations

import pickle
from pathlib import Path

import pytest

from decoy import operands


def _scope(
    origin: str = "marker", start: str = "cwd", branch: str = "declared"
) -> operands.RunScope:
    name = operands.owned("orders") if branch == "declared" else None
    return operands.run_scope(
        Path("/work/proj/out/orders"),
        origin,
        start,
        branch,
        name,
        operands.owned("20261220T010203-ab12"),
    )


def test_a_default_report_lookup_has_only_closed_fields() -> None:
    first = operands.target(operands.owned("orders"), "out_dir")
    where = operands.default_report(first)
    assert where.lookup() == {"kind": "default_report", "table": "orders", "root": "out_dir"}


def test_a_default_report_beside_a_withheld_target_carries_its_position() -> None:
    where = operands.default_report(operands.target(0, "out_dir"))
    assert where.lookup() == {
        "kind": "default_report",
        "table": "<withheld>",
        "index": "0",
        "root": "out_dir",
    }


def test_a_withheld_target_uses_the_display_marker() -> None:
    from decoy._display import WITHHELD

    assert operands.target(1, "out_dir").lookup()["table"] == WITHHELD


def test_the_text_forms_show_the_kind_only() -> None:
    where = operands.strict_report(_scope(), operands.owned("20261220T010203-ab12.post-scan.json"))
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
        operands.default_report("orders")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        operands.run_scope(Path("/p"), "marker", "cwd", "declared", None, "2026")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        operands.default_report(operands.target(operands.owned("orders"), "layout"))


@pytest.mark.parametrize(
    "factory", [operands.integrity_out, operands.result_file, operands.out_dir]
)
def test_flag_roots_carry_no_parts(factory) -> None:  # type: ignore[no-untyped-def]
    assert list(factory().lookup()) == ["kind"]


def test_a_run_folder_lookup_names_the_project_choice_and_the_pipeline_rule() -> None:
    where = operands.run_folder(_scope("flag", "cwd", "member_name"))
    assert where.lookup() == {
        "kind": "run_folder",
        "run_id": "20261220T010203-ab12",
        "project": "flag",
        "pipeline": "member_name",
    }
    walked = operands.run_folder(_scope("fallback", "config_dir", "hash")).lookup()
    assert walked["project"] == "config_dir_fallback" and walked["pipeline"] == "hash"


def test_the_exact_folder_needs_a_cwd_root_and_a_declared_name() -> None:
    exact = operands.run_folder(_scope("marker", "cwd", "declared")).exact
    assert exact == "/work/proj/out/orders/20261220T010203-ab12"
    assert operands.run_folder(_scope("fallback", "cwd", "declared")).exact == exact
    # Each part that carries an operand removes the path: a flag or env root, a walk from the
    # config's folder, and any pipeline folder named from the config path or the token.
    for origin, start in (("flag", "cwd"), ("env", "cwd"), ("marker", "config_dir")):
        assert operands.run_folder(_scope(origin, start, "declared")).exact is None
    for branch in ("member_name", "member_path", "stem", "hash"):
        assert operands.run_folder(_scope("marker", "cwd", branch)).exact is None


def test_a_declared_branch_without_an_owned_name_has_no_exact_folder() -> None:
    scope = operands.run_scope(
        Path("/p"), "marker", "cwd", "declared", None, operands.owned("20261220T010203-ab12")
    )
    assert operands.run_folder(scope).exact is None


def test_the_strict_report_is_exact_under_the_same_rule() -> None:
    leaf = operands.owned("20261220T010203-ab12.post-scan.json")
    assert operands.strict_report(_scope(), leaf).exact == (
        "/work/proj/out/orders/20261220T010203-ab12.post-scan.json"
    )
    assert operands.strict_report(_scope("flag"), leaf).exact is None


def test_a_scope_takes_only_the_closed_words() -> None:
    with pytest.raises(ValueError):
        operands.run_scope(Path("/p"), "typed", "cwd", "declared", None, operands.owned("x"))
    with pytest.raises(ValueError):
        operands.run_scope(Path("/p"), "marker", "here", "declared", None, operands.owned("x"))
    with pytest.raises(ValueError):
        operands.run_scope(Path("/p"), "marker", "cwd", "stem_of_config", None, operands.owned("x"))
    with pytest.raises(TypeError):
        operands.RunScope(Path("/p"), "marker", "cwd", "stem", None, operands.owned("x"))
