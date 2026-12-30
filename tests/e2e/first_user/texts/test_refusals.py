"""Refusals added after a first-user review: column names, diff pairs, `fit` header flags."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

import decoy
from decoy.__main__ import app

runner = CliRunner(env={"COLUMNS": "200"})

SECRET = "F05SECRET"
# The second spelling holds a comma, so splitting the list cuts the password in two.
CREDENTIAL_NAMES = [
    f"https://user:{SECRET}@example.org/data",
    f"id,https://user:{SECRET},x@example.org/data",
    f"https://example.org/data?token={SECRET}",
]


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    Path("n.csv").write_text("1\n2\n", encoding="utf-8")


def _assert_refused(result: Result, *written: str) -> None:
    assert result.exit_code == 1, result.output
    assert SECRET not in result.output + result.stderr, result.output
    assert "URL with credentials" in result.output + result.stderr, result.output
    assert not any(Path(name).exists() for name in written)


@pytest.mark.parametrize("names", CREDENTIAL_NAMES)
def test_scan_refuses_a_column_name_with_url_credentials(names: str) -> None:
    args = ["scan", "n.csv", "--no-header", "--column-names", names]
    _assert_refused(
        runner.invoke(app, [*args, "--show-fields", "--json", "-o", "s.json"]), "s.json"
    )


@pytest.mark.parametrize("names", CREDENTIAL_NAMES)
def test_init_refuses_a_column_name_with_url_credentials(names: str) -> None:
    args = ["init", "n.csv", "--no-header", "--column-names", names, "-o", "p.yaml"]
    _assert_refused(runner.invoke(app, args), "p.yaml")


@pytest.mark.parametrize("names", CREDENTIAL_NAMES)
def test_the_library_call_refuses_it_too(names: str) -> None:
    with pytest.raises(ValueError, match="URL with credentials") as caught:
        decoy.scan("n.csv", has_header=False, column_names=names.split(","))
    assert SECRET not in str(caught.value)


def test_a_url_without_credentials_is_still_a_name() -> None:
    args = ["scan", "n.csv", "--no-header", "--column-names", "https://example.org/data"]
    assert runner.invoke(app, args).exit_code == 0


def _scan_of(out: str, *tables: str) -> None:
    for name in tables:
        Path(f"{name}.csv").write_text("v\n1\n", encoding="utf-8")
    files = [f"{name}.csv" for name in tables]
    made = runner.invoke(app, ["scan", *files, "--has-header", "-o", out])
    assert made.exit_code == 0, made.output


def _diff(*extra: str) -> Result:
    return runner.invoke(app, ["scan", "diff", "old.json", "new.json", *extra])


@pytest.mark.parametrize("extra", [(), ("--table", "a")])
@pytest.mark.parametrize("old", [("a", "b"), ("a",)])
def test_diff_of_scans_with_no_common_table_says_so(
    old: tuple[str, ...], extra: tuple[str, ...]
) -> None:
    _scan_of("old.json", *old)
    _scan_of("new.json", "c", "d")
    result = _diff(*extra)
    assert result.exit_code == 1, result.output
    assert "share no table" in result.stderr and "--table" not in result.stderr, result.stderr


@pytest.mark.parametrize("extra", [(), ("--table", "b"), ("--table", "nope")])
def test_diff_asks_for_a_table_both_scans_hold(extra: tuple[str, ...]) -> None:
    _scan_of("old.json", "a", "b")
    _scan_of("new.json", "a", "c")
    result = _diff(*extra)
    assert result.exit_code == 1, result.output
    assert "a table that both scans hold" in result.stderr, result.stderr
    assert "(a" not in result.stderr, "it lists no table of only one scan"
    assert _diff("--table", "a").exit_code == 0


def test_two_scans_of_one_table_each_still_compare() -> None:
    _scan_of("old.json", "a")
    _scan_of("new.json", "c")
    assert _diff().exit_code == 0


def test_the_save_line_asks_for_the_same_tables() -> None:
    Path("a.csv").write_text("v\n1\n", encoding="utf-8")
    args = ["scan", "a.csv", "--no-header", "--column-names", "v", "--save", "--library", "lib"]
    result = runner.invoke(app, args)
    assert "after saving the same tables again, decoy scan diff --latest" in result.output


def test_fit_takes_a_column_named_like_a_header_flag() -> None:
    Path("dates.csv").write_text("--no-header\n2020-01-01\n2020-02-01\n", encoding="utf-8")
    result = runner.invoke(
        app, ["fit", "dates.csv", "--parse-dates", "--no-header", "-o", "f.json"]
    )
    assert result.exit_code == 0, result.output
    assert Path("f.json").exists()


# `@` closes a split password; a list without it holds none. The second has two commas. The
# first part reads as a port, so no name on its own looks like a credential.
@pytest.mark.parametrize(
    "names",
    [
        f"https://user:12345,{SECRET}@example.org",
        f"id,https://user:12345,67,{SECRET}@example.org",
        f"//user:12345,{SECRET}@example.org",
        f"https:\\\\user:12345,{SECRET}@example.org",
        f"\\\\user:12345,{SECRET}@example.org",
    ],
)
def test_a_password_split_by_commas_is_refused(names: str) -> None:
    args = ["scan", "n.csv", "--no-header", "--column-names", names]
    _assert_refused(runner.invoke(app, [*args, "--json", "-o", "s.json"]), "s.json")
    init = ["init", "n.csv", "--no-header", "--column-names", names, "-o", "p.yaml"]
    _assert_refused(runner.invoke(app, init), "p.yaml")
    with pytest.raises(ValueError, match="URL with credentials") as caught:
        decoy.scan("n.csv", has_header=False, column_names=names.split(","))
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "names",
    [
        ["https://example.org", "order total"],
        ["first name", "order total"],
        ["id", "someone@example.org"],
        ["km/h", "someone@example.org"],
    ],
)
def test_valid_names_pass_on_every_route(names: list[str]) -> None:
    Path("two.csv").write_text("1,2\n3,4\n", encoding="utf-8")
    flags = ["two.csv", "--no-header", "--column-names", ",".join(names)]
    scanned = runner.invoke(app, ["scan", *flags, "-o", "s.json"])
    assert scanned.exit_code == 0, scanned.output
    made = runner.invoke(app, ["init", *flags, "-o", "p.yaml"])
    assert made.exit_code == 0, made.output + made.stderr
    assert Path("p.yaml").exists()
    core = decoy.scan("two.csv", has_header=False, column_names=names)
    assert [f["name"] for f in core["tables"][0]["fields"]] == names


@pytest.mark.parametrize("table", ["a", "c", "nope"])
def test_diff_of_single_table_scans_says_to_leave_the_table_out(table: str) -> None:
    _scan_of("old.json", "a")
    _scan_of("new.json", "c")
    result = _diff("--table", table)
    assert result.exit_code == 1, result.output
    assert "leave out --table" in result.stderr, result.stderr
    assert "add --table" not in result.stderr, result.stderr


def test_the_one_table_both_scans_hold_may_still_be_named() -> None:
    _scan_of("old.json", "a")
    _scan_of("new.json", "a")
    assert _diff("--table", "a").exit_code == 0
