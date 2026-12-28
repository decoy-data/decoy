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
            "tables.people",
            "people",
            None,
            None,
        ),
        ("tables.people.columns.person.email", "tables.people", "people", None, None),
        ("tables.people.columns.person", None, "people", "person", None),
        ("tables[0].columns[0].weigths", None, "people", "email", "weigths"),
        ("targets.people.layout.columns.C", None, None, "C", None),
        ("global_settings.dp", None, None, None, None),
        ("tables.people", None, "people", None, None),
        (
            "tables.people.generate_columns.<name>",
            "tables.people.generate_columns.<withheld>",
            "people",
            None,
            None,
        ),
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
        ("tables.people.columns.nosuch.faker_type", "tables.people"),
        ("tables.people.columns.email.notakey", "tables.people.columns.email"),
        ("relationships[...].parent", "relationships"),
        (f"relationships[0].{CANARY}", "relationships[0]"),
        ("namespaces.{a,b}.declared_by", "namespaces"),
        (
            "tables.*.columns.*.provider_config.fpe_join_group." + CANARY,
            "tables[*].columns[*].provider_config",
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
        "tables[*].columns[*].provider_config"
    )
    assert config_place("tables.people.columns.email", None).where() is None


def test_where_names_table_column_and_option_through_slots() -> None:
    text = place("tables.people.generate_columns.who.faker_type").where()
    assert text is not None
    assert str(text) == " At table 'people', column 'who', option 'faker_type'."
    text = place(f"{PROVIDER}.charset").where()
    assert str(text) == " At table 'people', column 'email', option 'provider_config.charset'."
    assert place("tables.people.columns.person.email").where() is None
    assert place("tables.people").where() is None


def test_where_names_a_relationship_by_its_index() -> None:
    config = {"relationships": [{"namespace": CANARY}, {"namespace": CANARY}]}
    got = config_place("relationships[1].orphan_policy", config)
    assert got.location == "relationships[1].orphan_policy"
    assert str(got.where()) == " At relationships[1]."
    assert config_place("relationships[2].orphan_policy", config).where() is None
    assert config_place("relationships", config).where() is None


def test_a_dotted_column_name_is_cut_when_a_shorter_name_is_declared() -> None:
    got = place("tables.people.columns.person.email.faker_type")
    assert (got.column, got.option) == (None, None)
    assert got.location == "tables.people"


def _one(name: str, **extra: object) -> dict:
    return {"tables": [{"name": "people", "generate_columns": [{"name": name, **extra}]}]}


def test_a_dotted_name_fails_the_display_rule_so_it_is_cut_even_alone() -> None:
    got = config_place(
        "tables.people.generate_columns.person.email.faker_type", _one("person.email")
    )
    assert got.location == "tables.people.generate_columns.<withheld>.faker_type"
    assert (got.table, got.column, got.option) == ("people", None, None)


def test_a_value_after_a_terminal_token_is_never_accepted() -> None:
    assert place("tables.people.columns.email.weigths.provider_config").location == (
        "tables.people.columns.email.weigths"
    )
    assert place(f"{PROVIDER}.charset.charset").location == f"{PROVIDER}.charset"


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


def test_a_missing_option_with_a_dotted_sibling_still_names_no_column() -> None:
    cfg = {
        "tables": [
            {
                "name": "people",
                "generate_columns": [{"name": "person"}, {"name": "person.provider"}],
            }
        ]
    }
    got = config_place("tables.people.generate_columns.person.provider", cfg)
    assert got == ConfigPlace("tables.people", "people", None, None)


def test_a_dotted_name_with_a_shorter_sibling_is_cut_to_the_table() -> None:
    both = {"tables": [{"name": "t", "columns": [{"name": "p"}, {"name": "p.q", "x": 1}]}]}
    got = config_place("tables.t.columns.p.q.x", both)
    assert got == ConfigPlace("tables.t", "t", None, None)


def test_two_tables_that_both_fit_end_at_tables_with_no_attribution() -> None:
    cfg = {
        "tables": [
            {"name": "people", "generate_columns": [{"name": "person"}]},
            {"name": "people.generate_columns.person"},
        ]
    }
    got = config_place("tables.people.generate_columns.person.faker_type", cfg)
    assert got == ConfigPlace("tables", None, None, None)


@pytest.mark.parametrize("name", ["7", "*"])
def test_an_all_digit_or_star_declared_name_is_cut_at_the_slot(name: str) -> None:
    got = config_place(f"tables.people.generate_columns.{name}.faker_type", _one(name))
    assert got == ConfigPlace("tables.people", "people", None, None)


@pytest.mark.parametrize("tail", ["references.0", "references[0]"])
def test_an_index_below_a_written_option_ends_at_the_option(tail: str) -> None:
    got = place(f"tables.people.generate_columns.who.{tail}")
    assert got.location == "tables.people.generate_columns.who.references"


def test_an_index_off_a_slot_ends_the_path() -> None:
    assert place("global_settings.0").location == "global_settings"
    assert place("tables.people.row_count.0").location == "tables.people.row_count"


def test_an_all_digit_value_key_is_never_printed_as_an_index() -> None:
    cfg = {
        "tables": [
            {
                "name": "t",
                "columns": [{"name": "c", "provider_config": {"categories": {"90210": 1}}}],
            }
        ]
    }
    cfg["tables"][0]["columns"][0]["provider_config"]["categories"] = ["90210"]
    for path in (
        "tables.t.columns.c.provider_config.categories.90210",
        "tables.t.columns.c.provider_config.categories.*",
        "tables.t.columns.c.provider_config.categories.0",
    ):
        got = config_place(path, cfg)
        assert got.location == "tables.t.columns.c.provider_config.categories"
        assert "90210" not in (got.location or "")


def test_nothing_below_a_written_list_value_is_accepted() -> None:
    got = place("tables.people.columns.email.weigths.0")
    assert got.location == "tables.people.columns.email.weigths"


URL = "postgres://dbuser:s3cretpass@db.example.com/prod"


@pytest.mark.parametrize("slot", ["sources", "targets"])
def test_a_declared_name_the_display_rule_refuses_is_cut_at_the_slot(slot: str) -> None:
    got = config_place(f"{slot}.{URL}.type", {slot: {URL: {"type": "x"}}})
    assert got.location == f"{slot}.<withheld>.type"
    assert "s3cretpass" not in (got.location or "")
    assert got.location is not None and URL in got.location.lookup_text


def test_a_refused_table_or_column_name_is_cut_and_not_attributed() -> None:
    cfg = {"tables": [{"name": URL, "columns": [{"name": "c"}]}]}
    got = config_place(f"tables.{URL}.columns.c", cfg)
    assert got.location == "tables.<withheld>.columns.c" and got.table is None
    assert got.where() is None
    cols = {"tables": [{"name": "t", "columns": [{"name": URL}]}]}
    got = config_place(f"tables.t.columns.{URL}.x", cols)
    assert (got.table, got.column) == ("t", None) and got.where() is None
    assert "s3cretpass" not in (got.location or "")


def test_several_fits_cut_even_when_the_printable_name_is_listed_first() -> None:
    cfg = {
        "tables": [
            {
                "name": "people",
                "generate_columns": [{"name": "person.faker_type"}, {"name": "person"}],
            }
        ]
    }
    got = config_place("tables.people.generate_columns.person.faker_type", cfg)
    assert got == ConfigPlace("tables.people", "people", None, None)
    cfg["tables"][0]["generate_columns"].reverse()
    assert config_place("tables.people.generate_columns.person.faker_type", cfg) == got
