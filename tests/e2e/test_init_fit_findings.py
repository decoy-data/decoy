"""`init` writes a pipeline that fits the user's file; `fit`, `run` and `init` say what they did."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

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


# --- init --preset takes the columns from the file ----------------------------------------------


@pytest.mark.parametrize("name", ["p.yaml", "p.decoy"])
def test_a_preset_takes_the_columns_of_the_file(name: str) -> None:
    _csv("c.csv", "customer,email", "qamark1,qamark1@example.invalid")
    _ok("init", "--preset", "minimal", "--source", "c.csv", "--has-header", "-o", name, "--yes")
    _ok("validate", name)
    _ok("run", name, "--no-native")
    (masked,) = set(p.resolve() for p in Path().rglob("c.masked.csv"))
    assert "qamark1" not in masked.read_text(encoding="utf-8")


def test_a_column_the_preset_has_no_rule_for_is_redacted() -> None:
    _csv("c.csv", "account_status,plan", "open,gold")
    _ok("init", "--preset", "minimal", "--source", "c.csv", "-o", "p.yaml", "--json")
    assert _rules(_config()) == {"account_status": "passthrough", "plan": "redact"}


def test_a_keyed_preset_without_its_group_column_still_runs() -> None:
    _csv("c.csv", "first_name,dob,visits", "qamark,1990-02-03,4")
    _ok("init", "--preset", "hipaa", "--source", "c.csv", "-o", "p.yaml", "--json")
    columns = {c["name"]: c for c in _config()["tables"][0]["columns"]}
    assert list(columns) == ["first_name", "dob", "visits"]
    assert "group_by" not in columns["dob"]["provider_config"]
    _ok("run", "p.yaml", "--no-native")


def test_a_tsv_file_keeps_its_delimiter() -> None:
    _csv("c.tsv", "email\tplan", "qamark@example.invalid\tgold")
    _ok("init", "--preset", "minimal", "--source", "c.tsv", "-o", "p.yaml", "--json")
    assert _rules(_config()) == {"email": "redact", "plan": "redact"}
    _ok("run", "p.yaml", "--no-native")


def test_a_row_that_names_no_preset_column_is_not_read_as_a_header() -> None:
    """Without --has-header, a file with no header row must not put its first record in the file."""
    _csv("c.csv", "Qamarkname,Qamarktown", "Other,Place")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "-o", "p.yaml", "--yes")
    assert "Qamark" not in Path("p.yaml").read_text(encoding="utf-8")
    assert "Qamark" not in result.output
    assert "--has-header" in result.stderr
    assert "first_name" in _rules(_config())


def test_json_says_the_columns_are_the_presets() -> None:
    _csv("c.csv", "Qamarkname,Qamarktown", "Other,Place")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "-o", "p.yaml", "--json")
    assert json.loads(result.stdout)["warnings"][0]["code"] == "init_preset_columns_kept"


def test_the_header_flag_without_a_file_is_refused() -> None:
    result = _invoke("init", "--preset", "minimal", "-o", "p.yaml", "--has-header", "--json")
    assert result.exit_code == 1, result.output
    assert "--has-header" in result.output
    assert not Path("p.yaml").exists()


def test_preset_with_source_and_yes_asks_nothing() -> None:
    _csv("c.csv", "email", "qamark@example.invalid")
    result = _ok("init", "--preset", "minimal", "--source", "c.csv", "--yes", "-o", "p.yaml")
    assert "Input CSV path" not in result.output
    assert "wrote" in result.output


# --- init --preset generate writes a config that validates --------------------------------------


def test_generate_writes_a_placeholder_for_a_withheld_column() -> None:
    _csv("p.csv", "id,email", *(f"{i},qamark{i}@example.invalid" for i in range(20)))
    result = _ok("init", "p.csv", "--preset", "generate", "--has-header", "-o", "g.yaml", "--json")
    payload = json.loads(result.stdout)
    assert payload["placeholder_columns"] == ["email"]
    columns = {c["name"]: c for c in _config("g.yaml")["tables"][0]["generate_columns"]}
    assert columns["email"] == {"name": "email", "type": "constant", "value": "REDACTED"}
    assert columns["id"]["type"] == "statistical"
    _ok("validate", "g.yaml")
    _ok("run", "g.yaml", "--mode", "generate", "--no-native")
    for path in (Path("g.yaml"), Path("p.snapshot.json"), *Path().rglob("p.synthetic.csv")):
        assert "qamark" not in path.read_text(encoding="utf-8")


# --- fit says which option it ignored -----------------------------------------------------------


def _dates() -> None:
    _csv("a.csv", "seg,day", *(f"{'AB'[i % 2]},2020-01-{i % 28 + 1:02d}" for i in range(40)))


@pytest.mark.parametrize(
    ("flags", "code", "words"),
    [
        (["--joint", "seg,nosuch"], "fit_joint_column_unknown", ("--joint", "nosuch")),
        (["--parse-dates", "seg"], "fit_parse_dates_without_dates", ("--parse-dates", "seg")),
    ],
)
def test_fit_warns_about_an_ignored_option(flags: list[str], code: str, words: tuple) -> None:
    _dates()
    plain = _ok("fit", "a.csv", "--has-header", *flags)
    assert all(word in _words(plain.stderr) for word in words), plain.stderr
    result = _ok("fit", "a.csv", "--has-header", "--json", *flags)
    warning = json.loads(result.stdout)["warnings"][0]
    assert warning["code"] == code
    assert all(word in warning["message"] for word in words)


def test_fit_withholds_a_name_the_rules_refuse() -> None:
    _dates()
    result = _ok("fit", "a.csv", "--has-header", "--joint", "seg,https://u:qamark@h/x")
    assert "--joint" in result.stderr
    assert "qamark" not in result.output


def test_fit_with_known_options_warns_about_nothing() -> None:
    _dates()
    result = _ok("fit", "a.csv", "--has-header", "--parse-dates", "day", "--json")
    assert json.loads(result.stdout)["warnings"] == []


# --- texts --------------------------------------------------------------------------------------


def _generate(column: str) -> None:
    Path("g.decoy").write_text(
        'decoy 1\npipeline {\n  generate t rows 5000 to csv("t.csv") {\n'
        f"    {column}\n  }}\n}}\n",
        encoding="utf-8",
    )


def test_a_master_key_from_the_environment_is_named() -> None:
    _generate("id = sequence(1)")
    result = _invoke("run", "g.decoy", "--no-native", env={"DECOY_MASTER_KEY": "ab" * 32})
    assert result.exit_code == 2, result.output
    assert "DECOY_MASTER_KEY" in result.output


def test_uniqueness_impossible_names_the_column_without_verbose() -> None:
    _generate("e = faker(first_name, unique: true)")
    result = _invoke("run", "g.decoy", "--no-native")
    text = _words(result.output)
    assert result.exit_code == 1, result.output
    assert "uniqueness_impossible: Uniqueness impossible. Column e of table t" in text
    assert "drop unique" in text
    assert "5,000" not in text
