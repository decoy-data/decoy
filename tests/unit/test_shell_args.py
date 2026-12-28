"""A printed command carries a user's name or path as one argument, on both kinds of shell.

The platform is a parameter here, so both are checked on any system.
"""

from __future__ import annotations

import shlex

import pytest

from decoy import _shell_args
from decoy._shell_args import FILE_PLACEHOLDER, name_arg, path_arg

# Names a Windows shell would read as more than text, or could read as a quote.
NOT_TEXT_ON_WINDOWS = [
    "$(x).yaml",
    "$name.yaml",
    "%PATH%.yaml",
    "a`b.yaml",
    "go!.yaml",
    "a\u201cb.yaml",
    "a\u201db.yaml",
    "a\u201eb.yaml",
    "a\u2018b.yaml",
    "a\u2019b.yaml",
    'a"b.yaml',
    "a&b.yaml",
    "a|b.yaml",
    "a^b.yaml",
    "a<b.yaml",
    "a>b.yaml",
    "a;b.yaml",
    "a*b.yaml",
    "a?b.yaml",
    "a\u00a0b.yaml",
    "C:\\my folder\\",
    "folder\\",
    'x" & calc & "',
    "\u201cx.yaml",
]


@pytest.mark.parametrize("name", NOT_TEXT_ON_WINDOWS)
def test_windows_prints_a_placeholder_for_a_name_that_is_not_text_to_both_shells(name: str) -> None:
    assert path_arg(name, windows=True) == FILE_PLACEHOLDER
    assert name_arg(name, "<field>", windows=True) == "<field>"


@pytest.mark.parametrize(
    "name",
    [
        "my cards.yaml",
        "report (1).yaml",
        "o'neil.yaml",
        "a+b=c,d@e#f[1]{2}.yaml",
        "caf\u00e9.yaml",
        "cafe\u0301.yaml",
        "C:\\Program Files\\x.yaml",
    ],
)
def test_windows_quotes_a_name_of_plain_characters(name: str) -> None:
    assert path_arg(name, windows=True) == f'"{name}"'


@pytest.mark.parametrize("name", ["pipeline.yaml", "C:\\work\\a_b-1.yaml", "~/x/y.csv"])
def test_windows_needs_no_quotes_for_the_plain_set(name: str) -> None:
    assert path_arg(name, windows=True) == name


@pytest.mark.parametrize("name", [n for n in NOT_TEXT_ON_WINDOWS if not n.endswith("\\")])
def test_posix_quotes_every_name_as_one_word(name: str) -> None:
    assert shlex.split(path_arg(name, windows=False)) == [name]


@pytest.mark.parametrize("windows", [True, False])
def test_a_line_break_gets_the_placeholder_and_a_leading_dash_is_not_an_option(
    windows: bool,
) -> None:
    assert path_arg("a\nb", windows=windows) == FILE_PLACEHOLDER
    assert path_arg("-cards.yaml", windows=windows) == "./-cards.yaml"
    assert name_arg("-v", "<field>", windows=windows) == "<field>"


def test_the_running_system_decides_when_no_platform_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_shell_args, "_WINDOWS", True)
    assert path_arg("$(x).yaml") == FILE_PLACEHOLDER
    monkeypatch.setattr(_shell_args, "_WINDOWS", False)
    assert path_arg("$(x).yaml") == "'$(x).yaml'"
