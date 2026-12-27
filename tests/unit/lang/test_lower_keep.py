"""`keep: [state]` in a `{...}` group statement, its explain record and its guides.

The kept column is an ordinary `passthrough` entry that the group reads; only the masked members
carry the group's call. Everything here but the run test needs no engine support for `keep`; the
run test needs an engine whose composite descriptors carry `keep_roles`.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from decoy.cli.compile_explain import _extract_tables_info
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.lang._scaffold import expected_marks
from decoy.lang import LangError, compile_text, convert_config, emit_yaml, lower_text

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


# --- the two address statements lower to the YAML form with a passthrough state ---------------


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


# --- a keep name outside the group, and a group left too small ---------------------------------


def _codes(*lines: str) -> tuple[Any, ...]:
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


def test_a_member_the_provider_cannot_keep_is_refused() -> None:
    problems = _codes("{city, state, zip} : faker(composite_city_state_zip, keep: [city])")
    assert [p.code for p in problems] == ["lang.keep_not_in_group"]


def test_a_keep_option_on_a_plain_column_is_still_the_option() -> None:
    assert _columns("zip : truncate(length: 3, keep: head)") == [
        {"name": "zip", "strategy": "truncate", "provider_config": {"length": 3, "keep": "head"}}
    ]


# --- a provider with no keep roles lowers exactly as it did before ------------------------------

# The columns the compiler wrote for this statement before `keep` could move a column (taken
# from the commit before the feature).
_NAME_EMAIL_KEEP = [
    {
        "name": name,
        "strategy": "faker",
        "provider": "composite_name_email",
        "provider_config": {"keep": ["email"]},
        "coherent_with": [other for other in ("first_name", "last_name", "email") if other != name],
    }
    for name in ("first_name", "last_name", "email")
]


def test_keep_on_a_provider_without_keep_roles_is_left_alone() -> None:
    line = "{first_name, last_name, email} : faker(composite_name_email, keep: [email])"
    assert _columns(line) == _NAME_EMAIL_KEEP


def test_keep_on_such_a_provider_names_no_diagnostic_for_a_stranger() -> None:
    line = "{first_name, last_name} : faker(composite_name_email, keep: [county])"
    assert [c["name"] for c in _columns(line)] == ["first_name", "last_name"]


def test_a_config_with_keep_on_such_a_provider_converts_as_one_plain_group() -> None:
    config = _config(_NAME_EMAIL_KEEP)
    text = convert_config(config)
    assert "{first_name, last_name, email} : faker(composite_name_email, keep: [email])" in text
    assert compile_text(text).config["tables"][0]["columns"] == _NAME_EMAIL_KEEP


# --- the two spellings of a group's provider mean the same ------------------------------------

_POSITIONAL = "composite_city_state_zip, keep: %s, dtype: string"
_NAMED = "provider: composite_city_state_zip, keep: %s, dtype: string"


@pytest.mark.parametrize("keep", ["[state]", "[state, county]", '[state, {token: "example"}]'])
def test_a_positional_and_a_named_provider_lower_the_same_way(keep: str) -> None:
    def outcome(call: str) -> tuple[str, object]:
        try:
            return ("config", _columns("{city, state, zip} : faker(" + call + ")"))
        except LangError as error:
            return ("refused", [(p.code, p.message) for p in error.diagnostics])

    assert outcome(_POSITIONAL % keep) == outcome(_NAMED % keep)


def test_a_named_provider_still_keeps_the_state() -> None:
    columns = _columns("{city, state, zip} : faker(" + _NAMED % "[state]" + ")")
    assert [c["strategy"] for c in columns] == ["faker", "passthrough", "faker"]


# --- the provider binding keeps its arity, duplicate and span rules -----------------------------


@pytest.mark.parametrize(
    ("call", "code"),
    [
        ("faker(composite_address, composite_address)", "lang.strategy_arguments"),
        ("faker(composite_address, provider: composite_address)", "lang.option_repeated"),
        ("faker(provider: composite_address, provider: composite_address)", "lang.option_repeated"),
    ],
    ids=["two-positional", "both-spellings", "named-twice"],
)
def test_the_provider_binding_keeps_its_errors_and_spans(call: str, code: str) -> None:
    line = "{street_address, city, state, zip} : " + call
    problems = _codes(line)  # one per group member, all the same refusal
    assert {p.code for p in problems} == {code}
    problem = problems[0]
    assert problem.span is not None
    written = _program(line).splitlines()[problem.span.line - 1]
    # The error points at the second spelling: the extra plain value, or the repeated option.
    starts = "composite_address" if code == "lang.strategy_arguments" else "provider"
    assert written[problem.span.column - 1 :].startswith(starts)
    assert (
        written.index(starts, written.index("faker(")) < problem.span.column - 1
        or starts == "provider"
    )


# --- a keep entry that is not a name -----------------------------------------------------------


@pytest.mark.parametrize("entry", ['{token: "example"}', "[state]", "3", "true"])
def test_a_keep_entry_that_is_not_a_name_is_refused_at_its_span(entry: str) -> None:
    line = f"{{city, state, zip}} : faker(composite_city_state_zip, keep: [state, {entry}])"
    (problem,) = _codes(line)
    assert problem.code == "lang.keep_not_in_group"
    assert problem.span is not None
    assert "example" not in problem.message
    written = _program(line).splitlines()[problem.span.line - 1]
    assert written[problem.span.column - 1 :].startswith(entry[0])


# --- explain shows the kept column and what `keep` means for each strategy ---------------------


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


_CANARY = "SecretCanary"
_UNVERIFIABLE = {
    "passthrough": [{"name": "a", "strategy": "passthrough", "provider_config": {"keep": _CANARY}}],
    "truncate": [
        {"name": "a", "strategy": "truncate", "provider_config": {"length": 2, "keep": _CANARY}}
    ],
    "group-with-unknown-name": [
        {**_keep_columns()[0], "provider_config": {"keep": [_CANARY]}},
        {"name": "state", "strategy": "passthrough"},
    ],
    "other-provider": [
        {
            "name": "a",
            "strategy": "faker",
            "provider": "composite_name_email",
            "provider_config": {"keep": [_CANARY]},
        }
    ],
}


@pytest.mark.parametrize("columns", _UNVERIFIABLE.values(), ids=_UNVERIFIABLE.keys())
def test_explain_repeats_no_keep_text_it_cannot_verify(columns: list[dict[str, Any]]) -> None:
    assert _CANARY not in str(_extract_tables_info(_config(columns)))


_FLAGS = [["--explain"], ["--explain", "--json"]]


def _explain(tmp_path: Path, columns: list[dict[str, Any]], flags: list[str]) -> str:
    """The output of `validate compile` on a one-table config; the command must succeed."""
    from typer.testing import CliRunner

    from decoy.__main__ import app

    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(_config(columns)), encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", "compile", str(path), *flags])
    assert result.exit_code == 0, result.output
    assert "Table:" in result.output or '"tables"' in result.output
    return result.output


def _explain_refused(
    tmp_path: Path,
    columns: list[dict[str, Any]],
    flags: list[str],
    code: str = "composite_keep_invalid",
) -> str:
    """The output of `validate compile` on a config the engine refuses with `code`."""
    from typer.testing import CliRunner

    from decoy.__main__ import app

    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(_config(columns)), encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", "compile", str(path), *flags])
    assert result.exit_code == EXIT_INPUT, result.output
    if "--json" in flags:
        body = json.loads(result.output)
        assert body["status"] == "error"
        assert body["code"] == code
        assert "tables" not in body
    else:
        assert code in result.output
        assert "Table:" not in result.output
    return result.output


@pytest.mark.parametrize("flags", _FLAGS)
def test_a_keep_on_a_strategy_without_that_option_is_refused_and_not_repeated(
    tmp_path: Path, flags: list[str]
) -> None:
    columns = [
        {"name": "a", "strategy": "passthrough", "provider_config": {"keep": "SecretCanary"}}
    ]
    output = _explain_refused(tmp_path, columns, flags, "strategy_option_unknown")
    assert "SecretCanary" not in output


_LONE_STATE = {
    "name": "state",
    "strategy": "passthrough",
    "provider": "composite_city_state_zip",
    "provider_config": {"keep": ["state"]},
}


def test_a_lone_passthrough_column_is_no_group_in_explain() -> None:
    assert _records([_LONE_STATE])["state"]["keep"] is None


@pytest.mark.parametrize("flags", _FLAGS)
def test_compile_explain_describes_no_group_for_a_lone_passthrough_column(
    tmp_path: Path, flags: list[str]
) -> None:
    output = _explain_refused(tmp_path, [_LONE_STATE], flags)
    assert "named columns" not in output
    assert "keeps state" not in output


@pytest.mark.parametrize("flags", _FLAGS)
def test_compile_explain_describes_a_real_address_group(tmp_path: Path, flags: list[str]) -> None:
    if not _engine_keeps_a_column():
        pytest.skip("the pinned engine has no `keep` for address groups yet")
    output = _explain(tmp_path, _keep_columns(), flags)
    assert "named columns" in output


_COUNTRY_GROUP = [
    {
        "name": name,
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "coherent_with": [other for other in ("city", "state", "zip") if other != name],
        "provider_config": {"keep": ["country"]},
    }
    for name in ("city", "state", "zip")
] + [{"name": "country", "strategy": "passthrough"}]


def test_an_unrelated_passthrough_column_is_not_a_kept_member() -> None:
    assert [r["keep"] for r in _records(_COUNTRY_GROUP).values()] == [None] * 4


@pytest.mark.parametrize("flags", _FLAGS)
def test_compile_explain_describes_no_group_note_for_an_unrelated_kept_name(
    tmp_path: Path, flags: list[str]
) -> None:
    output = _explain_refused(tmp_path, _COUNTRY_GROUP, flags)
    assert "named columns" not in output
    assert "keeps country" not in output


def test_no_consumer_compares_a_strategy_to_the_passthrough_word() -> None:
    """The role check lives in one place; explain and conversion ask it, they never copy it."""
    import ast

    src = Path(__file__).resolve().parents[3] / "src" / "decoy"
    for rel in ("cli/lang/_keep.py", "lang/_convert.py", "lang/groups/__init__.py"):
        tree = ast.parse((src / rel).read_text(encoding="utf-8"))
        words = [
            n for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == "passthrough"
        ]
        assert words == [], rel


def test_a_column_without_keep_has_no_keep_record() -> None:
    assert _records([{"name": "id", "strategy": "hash", "namespace": "ids"}])["id"]["keep"] is None


# --- one `?` mark for a reviewed column inside a keep group ------------------------------------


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


# --- the run keeps the state (needs an engine that supports `keep`) ----------------------------


def _engine_keeps_a_column() -> bool:
    from decoy_engine.generation.composite import CompositeDescriptor

    return "keep_roles" in {f.name for f in dataclasses.fields(CompositeDescriptor)}


def test_a_run_keeps_the_state_and_counts_the_unknown_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mask_secret: str
) -> None:
    if not _engine_keeps_a_column():
        pytest.skip("the pinned engine has no `keep` for address groups yet")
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

    result = CliRunner().invoke(app, ["run", "p.decoy", "--mask-secret", mask_secret])

    assert result.exit_code == 0, result.output
    # A relative target lands in this run's folder, the one `LATEST` names.
    (latest,) = (tmp_path / "out").glob("*/LATEST")
    run_folder = latest.parent / latest.read_text(encoding="utf-8").strip()
    written = run_folder / "out" / "b.csv"
    with written.open(newline="", encoding="utf-8") as handle:
        out = list(csv.reader(handle))[1:]
    assert [line[1] for line in out] == [row[1] for row in rows]
    (line,) = [x for x in result.output.splitlines() if "locality_keep_unknown_value" in x]
    assert re.search(r"rows=1\b", line)
    assert "Tex" not in line


# --- every `.decoy` example of this feature in the guides compiles -----------------------------


def _group_examples() -> list[tuple[str, str]]:
    found = []
    for page in sorted(_GUIDES.glob("*.md")):
        text = page.read_text("utf-8")
        for kind, body in re.findall(r"```(decoy|decoy-mask)\n(.*?)```", text, re.DOTALL):
            if "composite_city_state_zip" in body:
                found.append((page.name, body if kind == "decoy" else _program(*body.splitlines())))
    return found


def test_the_guides_show_a_group_with_and_without_keep() -> None:
    pages = {page for page, _ in _group_examples()}
    assert {"03-joins-and-groups.md", "cheat-sheet.md"} <= pages
    programs = [program for _, program in _group_examples()]
    assert any("keep: [state]" in p for p in programs)
    assert any("keep" not in p for p in programs)
    page_03 = (_GUIDES / "03-joins-and-groups.md").read_text("utf-8")
    assert "composite_city_state_zip, dtype: string)" in page_03
    assert "keep: [state]" in page_03


@pytest.mark.parametrize(("page", "program"), _group_examples(), ids=lambda x: str(x)[:24])
def test_a_keep_example_in_a_guide_compiles(page: str, program: str) -> None:
    columns = compile_text(program).config["tables"][0]["columns"]
    keeps = [c.get("provider_config", {}).get("keep") for c in columns]
    if "keep: [state]" in program:
        assert keeps == [["state"], None, ["state"]]
        assert [c["strategy"] for c in columns] == ["faker", "passthrough", "faker"]
    else:
        assert keeps == [None] * 3
        assert {c["strategy"] for c in columns} == {"faker"}


# --- one keep decision: lowering and the config reader call the same function -----------------

# The state is written as a passthrough entry and is also still a masked peer of the other
# members. Lowering never writes that shape: a kept role sits outside `coherent_with`.
_KEPT_AND_MASKED = [
    {
        "name": name,
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "coherent_with": [other for other in ("city", "state", "zip") if other != name],
        "provider_config": {"keep": ["state"]},
    }
    for name in ("city", "zip")
] + [
    {
        "name": "state",
        "strategy": "passthrough",
        "provider": "composite_city_state_zip",
        "coherent_with": ["city", "zip"],
    }
]


def test_a_role_that_is_also_a_masked_peer_is_not_kept() -> None:
    from decoy.lang import group_heads

    heads, _ = group_heads(_KEPT_AND_MASKED)
    assert [group.kept for group in heads.values()] == [()]
    assert all(record["keep"] is None for record in _records(_KEPT_AND_MASKED).values())


@pytest.mark.parametrize("flags", _FLAGS)
def test_compile_explain_gives_no_keep_note_for_a_kept_role_that_is_a_masked_peer(
    tmp_path: Path, flags: list[str]
) -> None:
    output = _explain_refused(tmp_path, _KEPT_AND_MASKED, flags)
    assert "keeps state" not in output
    assert "named columns" not in output


def test_lowering_and_the_config_reader_call_the_same_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy.lang import group_heads, groups

    seen: list[str] = []
    real = groups.decide_keep

    def spy(*args: object, **kwargs: object) -> list[bool]:
        seen.append("call")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(groups, "decide_keep", spy)
    _columns("{city, state, zip} : faker(composite_city_state_zip, keep: [state])")
    after_lowering = len(seen)
    group_heads(_keep_columns())
    assert after_lowering > 0
    assert len(seen) > after_lowering


def test_a_decision_that_keeps_nothing_changes_both_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.lang import group_heads, groups

    monkeypatch.setattr(
        groups, "decide_keep", lambda provider, listed, *rest, **kw: [False] * len(listed)
    )
    with pytest.raises(LangError) as refused:
        _columns("{city, state, zip} : faker(composite_city_state_zip, keep: [state])")
    assert [d.code for d in refused.value.diagnostics] == ["lang.keep_not_in_group"]
    heads, _ = group_heads(_keep_columns())
    assert [group.kept for group in heads.values()] == [()]


# --- the option order of a column is the order the statement wrote ----------------------------

# Captured from the compiler before keep existed; a rule that never mentions `keep` must keep
# emitting the same text, since the YAML writer keeps insertion order.
_NAMED_TEXT = """c:
- name: email
  strategy: faker
  dtype: string
  provider: person_email
"""
_POSITIONAL_TEXT = """c:
- name: email
  strategy: faker
  provider: person_email
  dtype: string
"""


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("faker(dtype: string, provider: person_email)", _NAMED_TEXT),
        ("faker(person_email, dtype: string)", _POSITIONAL_TEXT),
    ],
)
def test_a_provider_is_emitted_where_the_statement_wrote_it(call: str, expected: str) -> None:
    columns = _columns("email : " + call)
    assert emit_yaml({"c": columns}) == expected


def test_keep_roles_agree_with_the_engine_descriptors() -> None:
    from decoy_engine.generation.composite import COMPOSITES

    from decoy.lang.groups import keep_roles

    assert {name: keep_roles(name) for name in COMPOSITES} == {
        name: frozenset(d.keep_roles) for name, d in COMPOSITES.items()
    }
    assert keep_roles("composite_city_state_zip") == frozenset({"state"})
    assert keep_roles("composite_address") == frozenset({"state"})
