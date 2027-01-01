"""A source file and a job that do not match: which column, by position, and what to do."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.e2e.first_mistakes._jobs import DATA_MARKER, both, job, messages, redact

D = DATA_MARKER
NO_RULE = (
    "Table 't': column 1 of 2 in the source file has no rule. Add a rule that masks it. "
    "Only if its values may stay readable: `strategy: passthrough`."
)
CASES: dict[str, tuple[dict[str, Any], str, str]] = {
    "column without rule": (job(), f"a,email\n{D},{D}@x.com\n", NO_RULE),
    "misspelled name": (
        job([redact("a"), redact("emial")]),
        f"a,email\n{D},{D}@x.com\n",
        "Table 't': column 2 of 2 in the source file has no rule, and the job names 'emial', "
        "which the file does not have. Check the spelling of 'emial'.",
    ),
    "name the file lacks": (
        job([redact("email"), redact("ghost")]),
        f"email\n{D}@x.com\n",
        "Table 't': the job lists column 'ghost', and the source file has no such column. "
        "Fix the name or remove the entry.",
    ),
    "a row with more cells": (
        job(),
        f"email\n{D}@x.com,{D}\n",
        "Table 't': a row in the source file has a different number of cells than the file has "
        "columns. Look for a missing delimiter, or for a delimiter inside a value that has no "
        "quotes around it.",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_message_says_what_does_not_match(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config, data, expected = CASES[name]
    found = both(tmp_path, monkeypatch, caplog, config, data=data)
    (message,) = messages(found)
    assert message.startswith(expected + " [source_file.")
    assert message.endswith("]")
    assert (found["validate exit"], found["run exit"]) == ("1", "1")


def test_the_passthrough_the_message_shows_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    shown = NO_RULE.split("`")[1]
    key, value = shown.split(": ")
    config = job([{"name": "a", key: value}, redact("email")])
    found = both(tmp_path, monkeypatch, caplog, config, data="a,email\n1,x@x.com\n")
    assert (found["validate exit"], found["run exit"]) == ("0", "0"), found["run text"]
