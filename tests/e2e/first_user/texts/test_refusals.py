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
    assert "URL with credentials" in result.stderr, result.stderr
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
        decoy.scan(["n.csv"], has_header=False, column_names=names.split(","))
    assert SECRET not in str(caught.value)


def test_a_url_without_credentials_is_still_a_name() -> None:
    args = ["scan", "n.csv", "--no-header", "--column-names", "https://example.org/data"]
    assert runner.invoke(app, args).exit_code == 0
