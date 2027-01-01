"""A mistake in the job file names its place and says what is wrong with it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.e2e.first_mistakes._jobs import JOB_MARKER, both, job, messages, redact

COLUMN = "table 't', column 'email'"

CASES = {
    "near key": (
        job([redact("email", stratgy=JOB_MARKER)]),
        f"Unknown key `stratgy` in {COLUMN}. Did you mean `strategy`?",
    ),
    "far key": (
        job([redact("email", zzz_extra=JOB_MARKER)]),
        f"Unknown key `zzz_extra` in {COLUMN}.",
    ),
    "key not safe to show": (
        job([redact("email", **{f"{JOB_MARKER} a b": 1})]),
        f"Unknown key in {COLUMN}.",
    ),
    "table key": (
        job(table={"colums": []}),
        "Unknown key `colums` in table 't'. Did you mean `columns`?",
    ),
    "top key": (
        job(relationship=[]),
        "Unknown key `relationship` at the top level. Did you mean `relationships`?",
    ),
    "in a relationship": (
        job(
            relationships=[
                {
                    "parent": {"table": "t", "columns": ["email"]},
                    "children": [{"table": "t", "columns": ["email"]}],
                }
            ]
        ),
        "Missing key `orphan_policy` in relationship 1.",
    ),
    "missing key": (job([{"strategy": "redact"}]), "Missing key `name` in table 't', column 1."),
    "wrong kind": (
        job({"email": JOB_MARKER}),
        "Wrong kind of value for `columns` in table 't'. It takes a list.",
    ),
    "type without parse_format": (
        job([{"name": "email", "strategy": "passthrough", "logical_type": "integer"}]),
        f"`logical_type` and `parse_format` go together in {COLUMN}. "
        "For `integer` add: `parse_format: {id: integer/ascii/v1}`",
    ),
    "other declared type refusal": (
        job(
            [
                {
                    "name": "email",
                    "strategy": "passthrough",
                    "logical_type": JOB_MARKER,
                    "parse_format": {"id": "integer/ascii/v1"},
                }
            ]
        ),
        f"The declared type in {COLUMN} does not allow one of its settings: `logical_type`, "
        "`parse_format`, `output_format` or `error_policy`.",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_message_names_the_place_and_the_fault(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config, expected = CASES[name]
    found = both(tmp_path, monkeypatch, caplog, config)
    assert expected in messages(found)
    assert (found["validate exit"], found["run exit"]) == ("1", "1")


def test_the_parse_format_the_message_shows_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    shown: str = CASES["type without parse_format"][1].split("add: `")[1].rstrip("`")
    import yaml

    column: dict[str, Any] = {"name": "email", "strategy": "passthrough", "logical_type": "integer"}
    found = both(
        tmp_path, monkeypatch, caplog, job([column | yaml.safe_load(shown)]), data="email\n41\n"
    )
    assert (found["validate exit"], found["run exit"]) == ("0", "0"), found["run text"]
