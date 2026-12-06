"""CL4 (24zf), AT-10 for `scan`: each error site writes the standard `decoy-error-v1` order,
`hint` as plain text, and no `code` (plan 7.4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_USAGE
from tests.e2e.first_user.test_items_error_envelope import SCHEMA

runner = CliRunner()


@pytest.fixture
def scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "raw.csv").write_text("email,age\na@x.com,4\nb@x.com,5\n", encoding="utf-8")
    (tmp_path / "bad.json").write_text("{nope", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    made = runner.invoke(app, ["scan", "raw.csv", "--has-header", "--output", "scan.json"])
    assert made.exit_code == 0, made.output
    return tmp_path


def _doc(argv: list[str]) -> dict:
    jsonschema = pytest.importorskip("jsonschema")
    result = runner.invoke(app, [*argv, "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    lines = result.stdout.strip().splitlines()
    assert len(lines) == 1, result.stdout
    doc = json.loads(lines[0])
    jsonschema.validate(doc, SCHEMA)
    return doc


def test_a_raw_data_file_gives_the_scan_it_first_hint(scans: Path) -> None:
    doc = _doc(["scan", "show", "raw.csv", "email"])

    assert list(doc) == ["command", "status", "error", "hint", "scan"]
    assert doc["hint"] == "scan it first: decoy scan raw.csv --has-header --output scan.json"
    assert doc["command"] == "scan show"


def test_a_bad_json_scan_gives_the_pass_the_file_hint(scans: Path) -> None:
    doc = _doc(["scan", "diff", "bad.json", "scan.json"])

    assert list(doc) == ["command", "status", "error", "hint", "scan"]
    assert doc["hint"] == "pass the JSON file produced by decoy scan --output scan.json"


def test_a_missing_field_with_a_close_name_suggests_it(scans: Path) -> None:
    doc = _doc(["scan", "show", "scan.json", "emial"])

    assert list(doc) == ["command", "status", "error", "hint", "scan", "field", "suggestion"]
    assert doc["suggestion"] == "email"
    assert doc["hint"] == "did you mean email"


def test_a_missing_field_with_no_close_name_lists_the_fields(scans: Path) -> None:
    doc = _doc(["scan", "show", "scan.json", "zzzzzz"])

    assert list(doc) == ["command", "status", "error", "hint", "scan", "field", "suggestion"]
    assert doc["suggestion"] is None
    assert doc["hint"] == "list all fields with decoy scan fields scan.json"


def test_two_stdin_scans_have_no_scan_member(scans: Path) -> None:
    doc = _doc(["scan", "diff", "-", "-"])

    assert list(doc) == ["command", "status", "error", "hint"]
    assert doc["hint"] == "pipe one scan, pass the other as a path."


def test_no_scan_error_has_a_code(scans: Path) -> None:
    for argv in (["scan", "show", "raw.csv", "x"], ["scan", "show", "scan.json", "zzz"]):
        assert "code" not in _doc(argv)


@pytest.mark.parametrize(
    "url", ["s3://user:DECOY_SECRET@host/scan.json", "s3:/user:DECOY_SECRET@host/scan.json"]
)
@pytest.mark.parametrize(
    "sub", [["show", "{u}", "email"], ["fields", "{u}"], ["diff", "{u}", "{u}"]]
)
@pytest.mark.parametrize("as_json", [False, True])
def test_a_remote_scan_location_is_never_echoed(
    scans: Path, url: str, sub: list[str], as_json: bool
) -> None:
    argv = ["scan", *[a.replace("{u}", url) for a in sub], *(["--json"] if as_json else [])]
    result = CliRunner().invoke(app, argv)

    assert result.exit_code == EXIT_USAGE
    assert "DECOY_SECRET" not in result.stdout
    assert "DECOY_SECRET" not in result.stderr


@pytest.mark.parametrize(
    "url", ["s3://user:DECOY_SECRET@host/x.csv", "s3:/user:DECOY_SECRET@host/x.csv"]
)
def test_a_remote_scan_source_is_never_echoed(scans: Path, url: str) -> None:
    result = CliRunner().invoke(app, ["scan", url, "--has-header"])

    assert result.exit_code != 0
    assert "DECOY_SECRET" not in result.stdout
    assert "DECOY_SECRET" not in result.stderr


def test_a_local_scan_with_a_hash_in_its_name_is_read(scans: Path) -> None:
    odd = scans / "scan#1.json"
    odd.write_text((scans / "scan.json").read_text(encoding="utf-8"), encoding="utf-8")
    for path in (str(odd), "//" + str(odd).lstrip("/")):
        result = CliRunner().invoke(app, ["scan", "show", path, "email"])
        assert result.exit_code == 0, result.output


_LOCATORS = ["s3://user:DECOY_SECRET@host/{}", "s3:/user:DECOY_SECRET@host/{}"]
_ARGV = {
    "scan": lambda u, f: ["scan", u.format("x.csv"), "--has-header"],
    "show": lambda u, f: ["scan", "show", u.format(f), "email"],
    "fields": lambda u, f: ["scan", "fields", u.format(f)],
    "diff": lambda u, f: ["scan", "diff", u.format(f), u.format(f)],
}


@pytest.mark.parametrize("exists", [False, True], ids=["error-path", "success-path"])
@pytest.mark.parametrize("as_json", [False, True], ids=["human", "json"])
@pytest.mark.parametrize("locator", _LOCATORS)
@pytest.mark.parametrize("cmd", list(_ARGV))
def test_no_scan_command_prints_a_locator_secret(
    scans: Path, cmd: str, locator: str, as_json: bool, exists: bool
) -> None:
    """The guard: no print site of any scan subcommand may carry a locator's password."""
    if exists:  # a real local file under a credential-shaped directory name
        home = scans / "s3:" / "user:DECOY_SECRET@host"
        home.mkdir(parents=True)
        (home / "scan.json").write_text((scans / "scan.json").read_text(encoding="utf-8"))
        (home / "x.csv").write_text((scans / "raw.csv").read_text(encoding="utf-8"))
    argv = _ARGV[cmd](locator, "scan.json")
    result = CliRunner().invoke(app, [*argv, *(["--json"] if as_json else [])])

    assert "DECOY_SECRET" not in result.stdout
    assert "DECOY_SECRET" not in result.stderr
    if not exists:
        assert result.exit_code != 0
