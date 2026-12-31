"""`decoy init --preset` writes a pipeline for the user's file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.init import _scaffold_source
from decoy.cli.project import SOURCE_SUFFIXES, source_descriptor

runner = CliRunner()
SECRET = "0123456789abcdef" * 4
ENV = {"COLUMNS": "400", "DECOY_MASK_SECRET": SECRET}


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)


def _csv(name: str, header: str, *rows: str) -> None:
    Path(name).write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")


def _invoke(*argv: str, **kwargs):
    return runner.invoke(app, list(argv), env={**ENV, **kwargs.pop("env", {})}, **kwargs)


def _ok(*argv: str, **kwargs):
    result = _invoke(*argv, **kwargs)
    assert result.exit_code == 0, result.output
    return result


def _words(text: str) -> str:
    return " ".join(text.split())


def _config(name: str = "p.yaml") -> dict:
    return yaml.safe_load(Path(name).read_text(encoding="utf-8"))


def _rules(config: dict) -> dict[str, str]:
    return {column["name"]: column["strategy"] for column in config["tables"][0]["columns"]}


# --- the header rule ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["p.yaml", "p.decoy"])
def test_a_preset_takes_the_columns_of_the_file(name: str) -> None:
    _csv("c.csv", "customer,email", "qamark1,qamark1@example.invalid")
    _ok("init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", name, "--yes")
    _ok("validate", name)
    _ok("run", name, "--no-native")
    (masked,) = set(p.resolve() for p in Path().rglob("c.masked.csv"))
    assert "qamark1" not in masked.read_text(encoding="utf-8")


@pytest.mark.parametrize("row", ["Qamarkname,Qamarktown", "email,Qamark Person"])
def test_without_the_flag_no_row_is_read_as_column_names(row: str) -> None:
    """A file with no header row must not put its first record into the pipeline."""
    _csv("c.csv", row, "other,place")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "-o", "p.yaml", "--yes")
    assert "Qamark" not in Path("p.yaml").read_text(encoding="utf-8")
    assert "Qamark" not in result.output
    assert "init.preset_columns_kept" in result.stderr and "--has-header" in result.stderr
    assert list(_rules(_config())) == [
        "first_name",
        "last_name",
        "email",
        "ssn",
        "account_status",
    ]


def test_json_carries_the_warning() -> None:
    _csv("c.csv", "email", "qamark@example.invalid")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "-o", "p.yaml", "--json")
    (warning,) = json.loads(result.stdout)["warnings"]
    assert warning["code"] == "init.preset_columns_kept"
    assert "--has-header" in warning["message"]


def test_a_row_the_scan_reads_as_data_keeps_the_preset() -> None:
    _csv("c.csv", "2024,2025", "1,2")
    result = _ok(
        "init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", "p.yaml", "--yes"
    )
    assert "init.preset_columns_kept" in result.stderr
    assert "c0" not in _rules(_config()) and "first_name" in _rules(_config())


def test_an_unreadable_parquet_file_keeps_the_preset_and_says_so() -> None:
    Path("c.parquet").write_bytes(b"not a parquet file")
    result = _ok("init", "--preset", "minimal", "--source", "c.parquet", "-o", "p.yaml", "--yes")
    assert "init.preset_columns_kept" in result.stderr
    assert "first_name" in _rules(_config())
    assert _config()["sources"]["people"]["format"] == "parquet"


def test_a_csv_that_cannot_be_read_with_the_flag_writes_nothing() -> None:
    Path("c.csv").write_bytes(b"a,b\x00\n1,2\n")
    result = _invoke(
        "init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", "p.yaml", "--yes"
    )
    assert result.exit_code != 0, result.output
    assert not Path("p.yaml").exists()


@pytest.mark.parametrize("flags", [[], ["--has-header"]])
def test_a_tsv_file_is_read_by_tab_whatever_columns_are_written(flags: list[str]) -> None:
    header = "first_name\tlast_name\temail\tssn\taccount_status"
    _csv("c.tsv", header, "a\tb\tqamark@example.invalid\tc\topen")
    for name in ("p.yaml", "p.decoy"):
        _ok("init", "--preset", "minimal", "--source", "c.tsv", *flags, "-o", name, "--yes")
        _ok("run", name, "--no-native")


def test_a_parquet_file_gives_its_columns() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq.write_table(pa.table({"email": ["qamark@example.invalid"], "plan": ["gold"]}), "c.parquet")
    _ok("init", "--preset", "minimal", "--source", "c.parquet", "-o", "p.yaml", "--json")
    assert _rules(_config()) == {"email": "redact", "plan": "redact"}
    assert _config()["sources"]["people"]["format"] == "parquet"
    _ok("run", "p.yaml", "--no-native")


def test_a_column_the_preset_has_no_rule_for_is_redacted() -> None:
    _csv("c.csv", "account_status,plan", "open,gold")
    _ok(
        "init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", "p.yaml", "--json"
    )
    assert _rules(_config()) == {"account_status": "passthrough", "plan": "redact"}


def test_a_tsv_file_keeps_its_delimiter() -> None:
    _csv("c.tsv", "email\tplan", "qamark@example.invalid\tgold")
    _ok(
        "init", "--preset", "minimal", "--source", "c.tsv", "--has-header", "-o", "p.yaml", "--json"
    )
    assert _rules(_config()) == {"email": "redact", "plan": "redact"}
    _ok("run", "p.yaml", "--no-native")


@pytest.mark.parametrize("suffix", sorted(SOURCE_SUFFIXES))
def test_the_preset_and_the_scaffold_declare_one_source_the_same_way(suffix: str) -> None:
    path = Path(f"c{suffix}")
    assert _scaffold_source(path) == source_descriptor(path)


# --- the secret follows the rules that are left -------------------------------------------------


def test_a_preset_with_no_keyed_rule_left_asks_for_no_secret() -> None:
    _csv("c.csv", "plan", "gold")
    _ok("init", "--preset", "hipaa", "--source", "c.csv", "--has-header", "-o", "p.yaml", "--json")
    assert "mask_secret_ref" not in _config()["global_settings"]
    result = runner.invoke(app, ["run", "p.yaml", "--no-native"], env={"COLUMNS": "400"})
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("name", "words"), [("p.yaml", "global_settings."), ("p.decoy", "secret ref(")]
)
def test_the_secret_note_is_written_for_the_kind_of_file(name: str, words: str) -> None:
    _csv("c.csv", "first_name,dob,visits", "qamark,1990-02-03,4")
    _ok("init", "--preset", "hipaa", "--source", "c.csv", "--has-header", "-o", name, "--json")
    comments = "".join(
        line for line in Path(name).read_text(encoding="utf-8").splitlines(True) if line[:1] == "#"
    )
    assert words in comments
    _ok("run", name, "--no-native")


def test_a_keyed_preset_without_its_group_column_drops_the_group() -> None:
    _csv("c.csv", "first_name,dob,visits", "qamark,1990-02-03,4")
    _ok("init", "--preset", "hipaa", "--source", "c.csv", "--has-header", "-o", "p.yaml", "--json")
    columns = {c["name"]: c for c in _config()["tables"][0]["columns"]}
    assert list(columns) == ["first_name", "dob", "visits"]
    assert "group_by" not in columns["dob"]["provider_config"]


# --- input that used to be dropped --------------------------------------------------------------


def test_stdout_gets_the_config_a_file_would_get() -> None:
    _csv("c.csv", "email,plan", "qamark@example.invalid,gold")
    argv = ("init", "--preset", "minimal", "--source", "c.csv", "--has-header", "--yaml")
    printed = _ok(*argv, "-o", "-").stdout
    _ok(*argv, "-o", "p.yaml", "--yes")
    shown, written = yaml.safe_load(printed), _config()
    assert shown["tables"] == written["tables"]
    assert shown["sources"]["people"]["path"].endswith("c.csv")


def test_a_second_file_is_named_as_not_used() -> None:
    _csv("a.csv", "email", "qamark@example.invalid")
    _csv("b.csv", "email", "qamark@example.invalid")
    result = _ok("init", "a.csv", "b.csv", "--preset", "minimal", "-o", "p.yaml", "--yes")
    assert "init.extra_source_ignored" in result.stderr and "file 2" in result.stderr


@pytest.mark.parametrize(
    "argv",
    [
        ["--preset", "minimal", "-o", "p.yaml"],
        ["member", "--preset", "minimal", "-o", "p.yaml"],
        ["NOTICE", "--preset", "minimal", "-o", "p.yaml"],  # a name, though a file is there
        ["--preset", "generate-banking", "-o", "p.yaml"],
        ["--preset", "generate-banking", "--source", "c.csv", "-o", "p.yaml"],
    ],
)
def test_the_header_flag_where_no_file_is_read_is_a_usage_error(argv: list[str]) -> None:
    _csv("c.csv", "email", "qamark@example.invalid")
    _csv("NOTICE", "email", "qamark@example.invalid")
    result = _invoke("init", *argv, "--has-header", "--json")
    assert result.exit_code == 2, result.output
    assert "usage.init_preset_scan_flag" in result.output
    assert not Path("p.yaml").exists()


def test_fit_and_init_judge_row_one_in_one_place(monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy.cli.scanning as scanning

    monkeypatch.setattr(scanning, "scan_first_row", lambda declared: (["email"], True))
    _csv("c.csv", "email", "qamark@example.invalid")
    fitted = _invoke("fit", "c.csv", "--has-header")
    assert fitted.exit_code == 1 and "looks like data" in _words(fitted.output)
    argv = ("init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", "p.yaml")
    kept = _ok(*argv, "--yes")
    assert "init.preset_columns_kept" in kept.stderr


def test_preset_with_source_and_yes_asks_nothing() -> None:
    _csv("c.csv", "email", "qamark@example.invalid")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "--yes", "-o", "p.yaml")
    assert "Input CSV path" not in result.output
    assert "wrote" in result.output


# --- init --preset generate --------------------------------------------------------------------


def test_generate_writes_a_placeholder_for_every_withheld_column() -> None:
    """A category column before the withheld ones must not hide them from the answer."""
    _csv(
        "p.csv",
        "city,id,email",
        *(f"{'Oslo' if i % 2 else 'Lima'},{i},qamark{i}@example.invalid" for i in range(20)),
    )
    result = _ok("init", "p.csv", "--preset", "generate", "--has-header", "-o", "g.yaml", "--json")
    payload = json.loads(result.stdout)
    withheld = json.loads(Path("p.snapshot.json").read_bytes())["redacted_columns"]
    assert {"id", "email"} <= set(withheld)
    assert payload["placeholder_columns"] == withheld
    columns = {c["name"]: c for c in _config("g.yaml")["tables"][0]["generate_columns"]}
    for name in withheld:
        assert columns[name] == {"name": name, "type": "constant", "value": "REDACTED"}
    for path in (Path("g.yaml"), Path("p.snapshot.json")):
        assert "qamark" not in path.read_text(encoding="utf-8")


def test_generate_names_a_column_through_the_display_rule() -> None:
    _csv("p.csv", "Patient Email", *(f"qamark{i}@example.invalid" for i in range(20)))
    result = _ok("init", "p.csv", "--preset", "generate", "--has-header", "-o", "g.yaml", "--json")
    assert json.loads(result.stdout)["placeholder_columns"] == ["<withheld>"]
    plain = _ok("init", "p.csv", "--preset", "generate", "--has-header", "-o", "h.yaml", "--yes")
    assert "Patient Email" not in plain.stderr
    _ok("validate", "g.yaml")


@pytest.mark.parametrize(
    "name",
    ["u:qamarkpw@host.csv", "d/u:qamarkpw@host.csv", "postgres:qamarkpw@h", "qamarkpw\x1b[31m.csv"],
)
def test_the_unused_file_warning_shows_no_password_and_no_control_character(name: str) -> None:
    _csv("a.csv", "email", "qamark@example.invalid")
    Path(name).parent.mkdir(exist_ok=True)
    _csv(name, "email", "qamark@example.invalid")
    result = _invoke("init", "a.csv", name, "--preset", "minimal", "-o", "p.yaml", "--yes")
    assert "qamarkpw" not in result.output and "\x1b" not in result.output
    if result.exit_code == 0:
        assert "init.extra_source_ignored" in result.stderr
        assert "file 2" in result.stderr
    else:
        assert not Path("p.yaml").exists()


@pytest.mark.parametrize("json_", [[], ["--json"]])
def test_a_column_label_that_holds_a_password_writes_no_scaffold(json_: list[str]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    label = "https://qamarkuser:qamarkpw@qamarkhost.invalid/x"
    pq.write_table(pa.table({label: ["a"], "plan": ["gold"]}), "c.parquet")
    result = _invoke(
        "init", "--preset", "minimal", "--source", "c.parquet", "-o", "p.yaml", "--yes", *json_
    )
    assert result.exit_code == 1, result.output
    assert "name_holds_password" in result.output
    assert "qamark" not in result.output
    assert not Path("p.yaml").exists()
