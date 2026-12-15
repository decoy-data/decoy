"""`render_scaffold` loads back to the config it was given (INIT-SCAN-SCAFFOLD C3a, M-C3d)."""

from __future__ import annotations

import pytest
import yaml

from decoy.cli.project._columns import UnsafeNameError, comment_text, render_scaffold

CONFIG = {
    "version": 2,
    "global_settings": {"seed": 42},
    "sources": {
        "t": {"type": "file", "format": "csv", "path": "../t.csv", "delimiter": "\t"},
        "u": {"type": "file", "format": "parquet", "path": "u.parquet"},
    },
    "tables": [
        {
            "name": "t",
            "columns": [
                {"name": "a: b # c", "strategy": "redact"},
                {"name": "-x", "strategy": "hash", "namespace": "-x"},
                {"name": '"q"', "strategy": "faker", "provider": "person_email"},
            ],
        },
        {"name": "u", "columns": [{"name": "id", "strategy": "redact"}]},
    ],
    "relationships": [],
    "targets": {
        "t": {"type": "file", "format": "csv", "path": "t.masked.csv"},
        "u": {"type": "file", "format": "parquet", "path": "u.masked.parquet"},
    },
}
NOTES = {("t", "a: b # c"): "A long note. " * 20, ("t", "-x"): "key: value # not a comment"}


def test_the_text_loads_back_to_the_config() -> None:
    body = render_scaffold(CONFIG, NOTES, header="# header\n")

    expected = {k: v for k, v in CONFIG.items() if k != "relationships"}
    assert yaml.safe_load(body) == expected
    assert body.count("# REVIEW:") == 2


def test_a_relationship_list_is_written_when_it_has_entries() -> None:
    rel = {"parent": {"table": "t", "columns": ["a"]}, "children": []}
    body = render_scaffold({**CONFIG, "relationships": [rel]}, {}, header="")

    assert yaml.safe_load(body)["relationships"] == [rel]


@pytest.mark.parametrize("bad", ["a\nb", "a\rb", "a\x00b", "a" + chr(0x2028) + "b"])
def test_a_control_character_in_a_name_is_refused(bad: str) -> None:
    config = {**CONFIG, "tables": [{"name": bad, "columns": []}]}

    with pytest.raises(UnsafeNameError):
        render_scaffold(config, {}, header="")
    with pytest.raises(UnsafeNameError):
        comment_text("from {name}", name=bad)


def test_comment_names_are_json_quoted() -> None:
    assert comment_text("from {name}", name='a "b"') == '# from "a \\"b\\""'
