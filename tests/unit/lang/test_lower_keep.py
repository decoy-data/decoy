"""GEO-KEEP G3: `keep: [state]` in a `{...}` group statement, its explain record and its guides.

The kept column is an ordinary `passthrough` entry that the group reads; only the masked members
carry the group's call. AT-C1 to AT-C4, AT-C6 and AT-C7 need no new engine. AT-C5 runs the engine
and is skipped until the pinned engine can keep a column.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from decoy.cli.compile_explain import _extract_tables_info
from decoy.cli.lang._scaffold import expected_marks
from decoy.lang import LangError, compile_text, convert_config, lower_text

_GUIDES = Path(__file__).resolve().parents[3] / "docs" / "guides" / "decoy-language"

_CITY_GROUP = "{city, state, zip} : faker(composite_city_state_zip, keep: [state], dtype: string)"
_STREET_GROUP = (
    "{street_address, city, state, zip} : faker(composite_address, keep: [state], dtype: string)"
)
_FILE = {"type": "file", "format": "parquet", "path": "t.parquet"}


def _program(*lines: str) -> str:
    body = "".join(f"    {line}\n" for line in lines)
    return (
        "decoy 1\n\npipeline {\n  seed 1\n\n"
        f'  mask t from csv("a.csv", header: true) to csv("b.csv") {{\n{body}  }}\n}}\n'
    )


def _columns(*lines: str) -> list[dict[str, Any]]:
    return compile_text(_program(*lines)).config["tables"][0]["columns"]


def _masked(name: str, provider: str, peers: list[str], **extra: object) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "faker",
        "provider": provider,
        "coherent_with": peers,
        "provider_config": {"keep": ["state"]},
        **extra,
    }


def _config(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": dict(_FILE)},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }


def _keep_columns(width: str = "string") -> list[dict[str, Any]]:
    provider = "composite_city_state_zip"
    return [
        _masked("city", provider, ["zip"], dtype=width),
        {"name": "state", "strategy": "passthrough", "dtype": width},
        _masked("zip", provider, ["city"], dtype=width),
    ]


# --- AT-C1: the two statements of the plan lower to the YAML form ------------------------------


def test_a_city_state_zip_group_keeps_the_state_as_a_passthrough_entry() -> None:
    assert _columns(_CITY_GROUP) == _keep_columns()


def test_an_address_group_keeps_the_state_and_lists_only_masked_peers() -> None:
    provider = "composite_address"
    kept = {"name": "state", "strategy": "passthrough", "dtype": "string"}
    masked = ["street_address", "city", "zip"]
    expected = [
        _masked(name, provider, [p for p in masked if p != name], dtype="string") for name in masked
    ]
    expected.insert(2, kept)
    assert _columns(_STREET_GROUP) == expected


def test_the_kept_entry_takes_the_place_the_statement_gave_it() -> None:
    columns = _columns("{state, city, zip} : faker(composite_city_state_zip, keep: [state])")
    assert [c["name"] for c in columns] == ["state", "city", "zip"]
    assert columns[0] == {"name": "state", "strategy": "passthrough"}


def test_a_group_with_no_declared_type_gives_the_kept_entry_none() -> None:
    columns = _columns("{city, state, zip} : faker(composite_city_state_zip, keep: [state])")
    assert columns[1] == {"name": "state", "strategy": "passthrough"}
    assert all("dtype" not in column for column in columns)


def test_a_group_without_keep_masks_every_member() -> None:
    columns = _columns("{city, state, zip} : faker(composite_city_state_zip)")
    assert [c["strategy"] for c in columns] == ["faker"] * 3
    assert columns[0]["coherent_with"] == ["state", "zip"]


def test_a_let_can_carry_the_keep_option() -> None:
    text = (
        "decoy 1\n\npipeline {\n  seed 1\n\n"
        "  let addr = faker(composite_city_state_zip, keep: [state], dtype: string)\n"
        '  mask t from csv("a.csv", header: true) to csv("b.csv") {\n'
        "    {city, state, zip} : addr\n  }\n}\n"
    )
    assert compile_text(text).config["tables"][0]["columns"] == _keep_columns()


# --- AT-C3: a keep name outside the group, and a group left too small --------------------------


def _codes(*lines: str) -> list[Any]:
    with pytest.raises(LangError) as caught:
        compile_text(_program(*lines))
    return caught.value.diagnostics


def test_a_keep_name_that_is_not_in_the_group_is_refused_at_its_span() -> None:
    line = "{city, state, zip} : faker(composite_city_state_zip, keep: [county])"
    (problem,) = _codes(line)
    assert problem.code == "lang.keep_not_in_group"
    assert problem.span is not None
    written = _program(line).splitlines()[problem.span.line - 1]
    assert written[problem.span.column - 1 :].startswith("county")


def test_each_unknown_keep_name_gets_its_own_diagnostic() -> None:
    line = "{city, state, zip} : faker(composite_city_state_zip, keep: [state, county, region])"
    assert [p.code for p in _codes(line)] == ["lang.keep_not_in_group"] * 2


def test_a_group_left_with_one_masked_member_is_too_small() -> None:
    problems = _codes("{city, state} : faker(composite_city_state_zip, keep: [state])")
    assert [p.code for p in problems] == ["lang.group_too_small"]


def test_a_group_that_keeps_every_member_is_too_small() -> None:
    problems = _codes("{city, state} : faker(composite_city_state_zip, keep: [city, state])")
    assert [p.code for p in problems] == ["lang.group_too_small"]


def test_a_keep_option_on_a_plain_column_is_still_the_option() -> None:
    assert _columns("zip : truncate(length: 3, keep: head)") == [
        {"name": "zip", "strategy": "truncate", "provider_config": {"length": 3, "keep": "head"}}
    ]


# --- AT-C4: explain shows the kept column and what `keep` means for each strategy --------------


def _records(columns: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    (table,) = _extract_tables_info(_config(columns))
    return {column["name"]: column for column in table["columns"]}


def test_explain_shows_the_kept_state_as_passthrough_and_keep_on_the_masked_members() -> None:
    records = _records(_keep_columns())
    assert records["state"]["strategy"] == "passthrough"
    assert records["state"]["keep"] is None
    for name in ("city", "zip"):
        keep = records[name]["keep"]
        assert keep["names"] == ["state"]
        assert "named columns" in keep["meaning"]
        assert "input value" not in keep["meaning"]


def test_explain_says_truncate_keep_retains_part_of_the_input_value() -> None:
    column = {
        "name": "zip",
        "strategy": "truncate",
        "provider_config": {"length": 3, "keep": "tail"},
    }
    keep = _records([column])["zip"]["keep"]
    assert keep["names"] == ["tail"]
    assert "input value" in keep["meaning"]
    assert "named columns" not in keep["meaning"]


def test_a_column_without_keep_has_no_keep_record() -> None:
    assert _records([{"name": "id", "strategy": "hash", "namespace": "ids"}])["id"]["keep"] is None


# --- AT-C6: one `?` mark for a reviewed column inside a keep group -----------------------------


@pytest.mark.parametrize("reviewed", [["state"], ["city"], ["city", "state", "zip"]])
def test_a_reviewed_column_in_a_keep_group_gets_one_mark(reviewed: list[str]) -> None:
    config = _config(_keep_columns())
    review = {("t", name): "check the state" for name in reviewed}
    text = convert_config(config, review=review)
    assert len(lower_text(text).unreviewed) == 1
    assert expected_marks(config, review) == 1


def test_a_reviewed_kept_column_before_its_group_head_is_one_mark() -> None:
    first, second, third = _keep_columns()
    config = _config([second, first, third])
    review = {("t", "state"): "check the state"}
    text = convert_config(config, review=review)
    assert len(lower_text(text).unreviewed) == 1
    assert expected_marks(config, review) == 1


# --- AT-C5: the run keeps the state (needs an engine that supports `keep`) ---------------------


def _engine_keeps_a_column() -> bool:
    from decoy_engine.generation.composite import CompositeDescriptor

    return "keep_roles" in {f.name for f in dataclasses.fields(CompositeDescriptor)}


def test_a_run_keeps_the_state_and_counts_the_unknown_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mask_secret: str
) -> None:
    if not _engine_keeps_a_column():
        pytest.skip("the pinned engine has no `keep` for address groups yet (GEO-KEEP G2)")
    from typer.testing import CliRunner

    from decoy.__main__ import app

    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    rows = [("Austin", "TX", "78701"), ("Reno", "NV", "89501"), ("Nowhere", "Tex", "00000")]
    (tmp_path / "a.csv").write_text(
        "city,state,zip\n" + "".join(",".join(row) + "\n" for row in rows), encoding="utf-8"
    )
    program = _program(_CITY_GROUP).replace('"b.csv"', '"out/b.csv"')
    (tmp_path / "p.decoy").write_text(program, encoding="utf-8")

    result = CliRunner().invoke(app, ["run", "p.decoy"])

    assert result.exit_code == 0, result.output
    out = (tmp_path / "out" / "b.csv").read_text(encoding="utf-8").splitlines()[1:]
    assert [line.split(",")[1] for line in out] == [row[1] for row in rows]
    (line,) = [x for x in result.output.splitlines() if "locality_keep_unknown_value" in x]
    assert re.search(r"rows=1\b", line)
    assert "Tex" not in line


# --- AT-C7: every `.decoy` example of this feature in the guides compiles ----------------------


def _keep_examples() -> list[tuple[str, str]]:
    found = []
    for page in sorted(_GUIDES.glob("*.md")):
        text = page.read_text("utf-8")
        for kind, body in re.findall(r"```(decoy|decoy-mask)\n(.*?)```", text, re.DOTALL):
            if "keep: [" in body:
                found.append((page.name, body if kind == "decoy" else _program(*body.splitlines())))
    return found


def test_the_guides_show_a_group_with_and_without_keep() -> None:
    pages = {page for page, _ in _keep_examples()}
    assert {"03-joins-and-groups.md", "cheat-sheet.md"} <= pages
    page_03 = (_GUIDES / "03-joins-and-groups.md").read_text("utf-8")
    assert "composite_city_state_zip, dtype: string)" in page_03
    assert "keep: [state]" in page_03


@pytest.mark.parametrize(("page", "program"), _keep_examples(), ids=lambda x: str(x)[:24])
def test_a_keep_example_in_a_guide_compiles(page: str, program: str) -> None:
    columns = compile_text(program).config["tables"][0]["columns"]
    assert any(c["strategy"] == "passthrough" for c in columns)
    assert any(c.get("provider_config", {}).get("keep") == ["state"] for c in columns)
