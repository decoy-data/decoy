"""`fit`, and `init --preset generate`, read a CSV only when row 1 is declared its column names."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.gen import fit_exact_snapshot

runner = CliRunner(env={"COLUMNS": "200"})

# Three made-up people and no header row: names, towns and jobs.
PEOPLE = (
    ("Ottoline Varga", "Kettlebridge", "Beekeeper"),
    ("Casimir Obi", "Dunmarrow", "Glazier"),
    ("Wilhelmina Sato", "Ferncastle", "Cartographer"),
)
MISSING = "say whether the first row is a header"
NEEDS_NAMES = "fit needs column names"

FIT = ["fit", "people.csv"]
FIT_DP = [*FIT, "--epsilon", "1.0", "--delta", "1e-6", "--dp-text", "name"]
GENERATE = ["init", "people.csv", "--preset", "generate", "-o", "p.yaml"]
ROUTES = {"fit": FIT, "fit-dp": FIT_DP, "init-generate": GENERATE}
MODES = {"text": [], "json": ["--json"], "quiet": ["--quiet"], "verbose": ["--verbose"]}


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    Path("people.csv").write_text("".join(",".join(row) + "\n" for row in PEOPLE), encoding="utf-8")


def _assert_refused(result: Result, text: str) -> None:
    """Exit 1 with `text`, no file written, and no cell in any stream or file."""
    said = result.stdout + result.stderr
    assert result.exit_code == 1, said
    assert text in said, said
    files = [p for p in Path().rglob("*") if p.is_file() and p.name != "people.csv"]
    for cell in (cell for row in PEOPLE for cell in row):
        assert cell not in said, (cell, said)
        for path in files:
            assert cell.encode() not in path.read_bytes(), (cell, path)
    assert [p.name for p in files if p.suffix in {".json", ".yaml"}] == []


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("route", ROUTES)
def test_a_csv_with_no_header_declaration_is_refused(route: str, mode: str) -> None:
    result = runner.invoke(app, [*ROUTES[route], *MODES[mode]])
    _assert_refused(result, MISSING)
    assert "--has-header" in result.stdout + result.stderr


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("route", ROUTES)
def test_no_header_is_refused_with_the_reason(route: str, mode: str) -> None:
    result = runner.invoke(app, [*ROUTES[route], "--no-header", *MODES[mode]])
    _assert_refused(result, NEEDS_NAMES)
    assert "add a header row" in result.stdout + result.stderr


def test_the_refusal_is_the_one_of_scan() -> None:
    scanned = runner.invoke(app, ["scan", "people.csv", "--json"])
    fitted = runner.invoke(app, [*FIT, "--json"])
    a, b = json.loads(scanned.stdout), json.loads(fitted.stdout)
    assert fitted.exit_code == scanned.exit_code == 1
    assert b["error"] == a["error"]
    assert set(b) == set(a)


@pytest.mark.parametrize("extra", [[], ["--rows", "2"], ["--include-values"]])
def test_has_header_fits_the_same_bytes_as_the_fit_itself(extra: list[str]) -> None:
    rows = ["city,n", *(f"{'ab'[i % 2]},{i}" for i in range(40))]
    Path("a.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "a.csv", "--has-header", *extra])
    assert result.exit_code == 0, result.output
    expected = fit_exact_snapshot(
        Path("a.csv"),
        row_limit=2 if "--rows" in extra else 1_000_000,
        include_values="--include-values" in extra,
    ).snapshot
    assert Path("a.snapshot.json").read_bytes() == json.dumps(expected, indent=1).encode()


def test_the_data_row_guard_still_stands_behind_has_header() -> None:
    Path("m.csv").write_text("ann@example.org,bo@example.org\n1,2\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "m.csv", "--has-header"])
    assert result.exit_code == 1
    assert "looks like data" in result.stderr
    assert "example.org" not in result.output + result.stderr
    assert not Path("m.snapshot.json").exists()


def test_a_column_may_be_named_like_the_header_flag() -> None:
    Path("dates.csv").write_text("--no-header\n2020-01-01\n2020-02-01\n", encoding="utf-8")
    args = ["fit", "dates.csv", "--has-header", "--parse-dates", "--no-header", "-o", "f.json"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert json.loads(Path("f.json").read_text())["columns"]["--no-header"]["kind"] == "datetime"


@pytest.mark.parametrize("command", ["fit", "init"])
def test_help_names_the_header_flags(command: str) -> None:
    result = runner.invoke(app, [command, "--help"])
    assert "--has-header" in result.output and "--no-header" in result.output


def test_generate_with_has_header_writes_the_pair_and_asks_nothing() -> None:
    Path("a.csv").write_text("n\n" + "".join(f"{i}\n" for i in range(40)), encoding="utf-8")
    args = ["init", "a.csv", "--preset", "generate", "-o", "p.yaml", "--has-header"]
    result = runner.invoke(app, args, input="")
    assert result.exit_code == 0, result.output
    assert Path("p.yaml").is_file() and Path("a.snapshot.json").is_file()


@pytest.mark.parametrize("name", [[], ["starter"]])
def test_generate_with_no_file_takes_no_header_flag(name: list[str]) -> None:
    args = ["init", *name, "--preset", "generate", "--has-header", "-o", "p.yaml"]
    result = runner.invoke(app, args)
    assert result.exit_code == 1, result.output
    assert "need a data file" in result.stderr
    assert not Path("p.yaml").exists()


@pytest.mark.parametrize("flags", [["--has-header"], ["--no-header"], []])
@pytest.mark.parametrize(
    "files",
    [["a.csv", "b.csv"], ["a.csv", "a.csv"], ["a.csv", "b.csv", "c.csv"]],
    ids=["two", "twice", "three"],
)
def test_generate_fits_one_file_and_refuses_more(files: list[str], flags: list[str]) -> None:
    for name in ("a.csv", "b.csv", "c.csv"):
        Path(name).write_text("n\n1\n2\n", encoding="utf-8")
    args = ["init", *files, "--preset", "generate", "-o", "p.yaml", *flags, "--json"]
    result = runner.invoke(app, args)
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)["code"] == "usage.init_generate_one_file"
    assert not Path("p.yaml").exists()
    assert list(Path().glob("*.snapshot.json")) == []


def test_generate_takes_no_file_twice_over_as_argument_and_source() -> None:
    for name in ("a.csv", "b.csv"):
        Path(name).write_text("n\n1\n2\n", encoding="utf-8")
    args = ["init", "a.csv", "--source", "b.csv", "--preset", "generate", "-o", "p.yaml"]
    result = runner.invoke(app, [*args, "--has-header"])
    assert result.exit_code == 1 and "Give the source file once" in result.stderr
    assert not Path("p.yaml").exists()
    assert list(Path().glob("*.snapshot.json")) == []


def test_the_app_imports_no_private_module_of_fit() -> None:
    source = Path(sys.modules["decoy.__main__"].__file__ or "").read_text(encoding="utf-8")
    assert "decoy.cli.fit._" not in source
