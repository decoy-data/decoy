"""`config_place` keeps only what the config declares of an engine path (F31 AC1c R4)."""

from __future__ import annotations

import pytest

from decoy.cli.gate._place import ConfigPlace, config_place

CANARY = "DECOY_CANARY_F31_6W3P"
CONFIG = {
    "version": 2,
    "tables": [
        {
            "name": "people",
            "columns": [
                {
                    "name": "email",
                    "strategy": "fpe",
                    "provider_config": {
                        "fpe_join_group": CANARY,
                        "categories": {CANARY: 1},
                        "charset": "digits",
                    },
                    "weigths": [1],
                },
                {"name": "person"},
                {"name": "person.email", "faker_type": "word"},
            ],
            "generate_columns": [{"name": "who", "faker_type": "word", "references": ["a"]}],
        }
    ],
    "sources": {"src": {}},
    "targets": {"people": {"layout": {"columns": [{"name": "C"}]}}},
    "global_settings": {"dp": {}},
}
PROVIDER = "tables.people.columns.email.provider_config"


def place(path: object, config: object = CONFIG) -> ConfigPlace:
    return config_place(path, config)


@pytest.mark.parametrize(
    ("path", "location", "table", "column", "option"),
    [
        ("tables.people.generate_columns.who.faker_type", None, "people", "who", "faker_type"),
        ("tables.people.generate_columns.who.references", None, "people", "who", "references"),
        (f"{PROVIDER}.fpe_join_group", None, "people", "email", "provider_config.fpe_join_group"),
        (
            "tables.people.columns.person.email.faker_type",
            None,
            "people",
            "person.email",
            "faker_type",
        ),
        ("tables.people.columns.person.email", None, "people", "person.email", None),
        ("tables.people.columns.person", None, "people", "person", None),
        ("tables[0].columns[0].weigths", None, "people", "email", "weigths"),
        ("targets.people.layout.columns.C", None, None, "C", None),
        ("global_settings.dp", None, None, None, None),
        ("tables.people", None, "people", None, None),
        ("tables.people.generate_columns.<name>", None, "people", None, None),
    ],
)
def test_a_declared_path_is_kept_whole(
    path: str, location: str | None, table: str | None, column: str | None, option: str | None
) -> None:
    got = place(path)
    assert got == ConfigPlace(location or path, table, column, option)


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        (f"{PROVIDER}.fpe_join_group.{CANARY}", f"{PROVIDER}.fpe_join_group"),
        (f"{PROVIDER}.categories.{CANARY}", f"{PROVIDER}.categories"),
        ("tables.nosuch.columns.email", "tables"),
        ("tables.people.columns.nosuch.faker_type", "tables.people.columns"),
        ("tables.people.columns.email.notakey", "tables.people.columns.email"),
        ("relationships[...].parent", "relationships"),
        ("namespaces.{a,b}.declared_by", "namespaces"),
        (
            "tables.*.columns.*.provider_config.fpe_join_group." + CANARY,
            "tables.*.columns.*.provider_config",
        ),
    ],
)
def test_the_first_token_that_fails_ends_the_path(path: str, kept: str) -> None:
    assert place(path).location == kept
    assert CANARY not in (place(path).location or "")


@pytest.mark.parametrize("path", [None, 5, "", "<plan_version>", ["tables"], b"tables"])
def test_a_path_that_is_not_a_walkable_string_has_no_place(path: object) -> None:
    assert place(path) == ConfigPlace()


def test_without_a_config_only_schema_keys_remain() -> None:
    assert config_place("tables.people.columns.email", None).location == "tables"
    assert config_place("global_settings.dp", None).location == "global_settings.dp"
    assert config_place("tables.*.columns.*.provider_config", None).location == (
        "tables.*.columns.*.provider_config"
    )
    assert config_place("tables.people.columns.email", None).where() is None


def test_where_names_table_column_and_option_through_slots() -> None:
    text = place("tables.people.generate_columns.who.faker_type").where()
    assert text is not None
    assert str(text) == " At table 'people', column 'who', option 'faker_type'."
    assert place("tables.people.columns.person.email").where() is not None
    assert place("tables.people").where() is None


def test_a_dotted_column_name_is_one_column_when_a_shorter_name_is_declared() -> None:
    got = place("tables.people.columns.person.email.faker_type")
    assert (got.column, got.option) == ("person.email", "faker_type")


AMBIG = {
    "tables": [
        {
            "name": "people",
            "generate_columns": [
                {"name": "person", "faker_type": "nope"},
                {"name": "person.faker_type"},
            ],
        }
    ]
}


def test_two_declared_names_that_both_fit_name_no_column() -> None:
    got = config_place("tables.people.generate_columns.person.faker_type", AMBIG)
    assert got == ConfigPlace("tables.people", "people", None, None)
    assert got.where() is None


def test_a_dotted_name_is_kept_when_the_shorter_name_does_not_own_the_next_token() -> None:
    both = {"tables": [{"name": "t", "columns": [{"name": "p"}, {"name": "p.q", "x": 1}]}]}
    assert config_place("tables.t.columns.p.q.x", both).column == "p.q"


def test_an_all_digit_value_key_is_never_printed_as_an_index() -> None:
    cfg = {
        "tables": [
            {
                "name": "t",
                "columns": [{"name": "c", "provider_config": {"categories": {"90210": 1}}}],
            }
        ]
    }
    for path in (
        "tables.t.columns.c.provider_config.categories.90210",
        "tables.t.columns.c.provider_config.categories.*",
    ):
        got = config_place(path, cfg)
        assert got.location == "tables.t.columns.c.provider_config.categories"
        assert "90210" not in (got.location or "")


def test_nothing_below_a_written_list_value_is_accepted() -> None:
    got = place("tables.people.columns.email.weigths.0")
    assert got.location == "tables.people.columns.email.weigths"
