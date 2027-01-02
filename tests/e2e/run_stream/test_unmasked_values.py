"""A run warns when a column that goes out unmasked holds an email address or an IBAN.

All values are made up.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.run._unmasked import UnmaskedCounter, unmasked_warnings
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner()
EMAIL_FOUND, IBAN_FOUND = "unmasked_email_found", "unmasked_iban_found"
FOUND = (EMAIL_FOUND, IBAN_FOUND)
INCOMPLETE = "unmasked_check_incomplete"
MAIL = "zz.person@example.test"
IBAN = "DE89370400440532013000"


def _pipeline(folder: Path, rows: list[str], columns: list[dict], unlisted: str = "") -> Path:
    (folder / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    (folder / "people.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": csv_source(folder / "people.csv")},
        "tables": [{"name": "people", "columns": columns}],
        "targets": {
            "people": {"type": "file", "format": "csv", "path": str(folder / "people.out.csv")}
        },
    }
    if unlisted:
        config["global_settings"]["unconfigured_column_policy"] = unlisted
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _keep(name: str) -> dict:
    return {"name": name, "strategy": "passthrough"}


def _hash(name: str) -> dict:
    return {"name": name, "strategy": "hash", "namespace": name}


def _run(pipeline: Path, *flags: str):
    return runner.invoke(app, ["run", str(pipeline), "--no-native", *flags])


def _found(warnings: list[dict]) -> list[tuple]:
    return sorted(
        (w["table"], w["column"], w["detail"]["kind"], w["detail"]["rows"])
        for w in warnings
        if w["code"] in FOUND
    )


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)


# id, note, mail: `note` is passed through and holds an address in one row and an IBAN in two.
ROWS = [
    "id,note,mail",
    f"1,write to {MAIL} today,{MAIL}",
    f"2,{IBAN},{MAIL}",
    "3,nothing here,",
    f"4,pay {IBAN},{MAIL}",
]
WANTED = [("people", "note", "email", 1), ("people", "note", "iban", 2)]


@pytest.mark.parametrize(
    "flags", [(), ("--chunked", "--chunk-size", "2")], ids=["plain", "chunked"]
)
def test_every_surface_names_the_column_and_counts_rows(
    tmp_path: Path, flags: tuple[str, ...]
) -> None:
    pipeline = _pipeline(tmp_path, ROWS, [_keep("id"), _keep("note"), _hash("mail")])
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"

    machine = _run(
        pipeline, *flags, "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _run(pipeline, *flags)

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    assert _found(json.loads(machine.stdout)["warnings"]) == WANTED
    counted = [w for w in json.loads(document.read_text())["warnings"] if w["code"] in FOUND]
    # The run result counts each kind of a column on its own.
    assert sorted((w["code"], w["column"], w["count"]) for w in counted) == [
        (EMAIL_FOUND, "note", 1),
        (IBAN_FOUND, "note", 2),
    ]
    text = " ".join(human.output.split())
    assert "column note goes out unmasked and holds an email address in 1 row" in text
    assert "column note goes out unmasked and holds an IBAN in 2 rows" in text
    for output in (machine.output, human.output, evidence.read_text(), document.read_text()):
        assert MAIL not in output and IBAN not in output


def test_a_column_the_pipeline_does_not_name_is_shown_by_position() -> None:
    # `run` refuses an undeclared source column today, so the label rule is checked directly:
    # a name the pipeline does not declare may be a data value of a file without a header.
    config = {
        "tables": [{"name": "people", "columns": [{"name": "id", "strategy": "passthrough"}]}],
        "targets": {"people": {"type": "file", "format": "csv", "path": "o.csv"}},
    }
    counter = UnmaskedCounter(config)
    counter.observe("people", pa.table({"id": ["1"], MAIL: [MAIL]}))
    ctx = SimpleNamespace(_unmasked=counter, config_dict=config, _sink=None, sample=None)

    (entry,) = unmasked_warnings(ctx)

    assert (entry["column"], entry["detail"]) == ("#2", {"kind": "email", "rows": 1})
    assert MAIL not in json.dumps(entry)


def test_masked_columns_and_other_values_say_nothing(tmp_path: Path) -> None:
    rows = ["id,mail,word", f"1,{MAIL},plain text"]
    columns = [
        _keep("id"),
        {"name": "mail", "strategy": "faker", "provider": "person_email", "namespace": "m"},
        _keep("word"),
    ]

    result = _run(_pipeline(tmp_path, rows, columns), "--json")

    assert result.exit_code == 0, result.output
    assert not any(code in result.stdout for code in (*FOUND, INCOMPLETE))


def test_a_derived_column_without_a_rule_is_counted_and_with_one_is_not(tmp_path: Path) -> None:
    rows = ["id,note", f"1,{MAIL}"]
    columns = [_keep("id"), _keep("note")]
    derive = [{"op": "derive", "column": "copy", "expression": "note"}]
    found = {}
    for case, extra in (("bare", []), ("ruled", [_hash("copy")])):
        folder = tmp_path / case
        folder.mkdir()
        pipeline = _pipeline(folder, rows, [*columns, *extra])
        config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
        config["tables"][0]["transforms"] = derive
        pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        result = _run(pipeline, "--json")
        assert result.exit_code == 0, result.output
        found[case] = [w[1] for w in _found(json.loads(result.stdout)["warnings"])]

    assert found == {"bare": ["copy", "note"], "ruled": ["note"]}


@pytest.mark.parametrize("error", [ValueError, MemoryError])
def test_a_failing_count_changes_nothing_but_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    columns = [_keep("id"), _keep("note"), _hash("mail")]
    plain, broken = tmp_path / "plain", tmp_path / "broken"
    plain.mkdir(), broken.mkdir()
    first = _run(_pipeline(plain, ROWS, columns), "--json")

    def fail(*_args: object) -> None:
        raise error(MAIL)

    monkeypatch.setattr(UnmaskedCounter, "_count", fail)
    second = _run(_pipeline(broken, ROWS, columns), "--json")

    assert first.exit_code == second.exit_code == 0, second.output
    assert (plain / "people.out.csv").read_bytes() == (broken / "people.out.csv").read_bytes()
    assert [w["code"] for w in json.loads(second.stdout)["warnings"] if w["code"] == INCOMPLETE]
    assert not any(code in second.stdout for code in FOUND) and MAIL not in second.stdout


def test_a_run_that_publishes_nothing_says_nothing(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, ROWS, [_keep("id"), _keep("note"), _hash("mail")])
    (tmp_path / "people.out.csv").mkdir()

    result = _run(pipeline, "--json")

    assert result.exit_code != 0
    assert not any(code in result.stdout for code in FOUND)


def test_one_row_with_both_kinds_is_one_and_one_in_the_result(tmp_path: Path) -> None:
    rows = ["id,note", f'1,"{MAIL} {IBAN}"']
    document = tmp_path / "result.json"

    result = _run(
        _pipeline(tmp_path, rows, [_keep("id"), _keep("note")]), "--result", str(document)
    )

    assert result.exit_code == 0, result.output
    counted = [w for w in json.loads(document.read_text())["warnings"] if w["code"] in FOUND]
    assert sorted((w["code"], w["count"]) for w in counted) == [(EMAIL_FOUND, 1), (IBAN_FOUND, 1)]


def test_names_the_display_rule_withholds_are_shown_by_position(tmp_path: Path) -> None:
    # "Home Email" and "Work Email" both print as `<withheld>`: alone they would read as one.
    rows = ["id,Home Email,Work Email", f"1,{MAIL},{MAIL}"]
    columns = [_keep("id"), _keep("Home Email"), _keep("Work Email")]
    document = tmp_path / "result.json"

    result = _run(_pipeline(tmp_path, rows, columns), "--json", "--result", str(document))

    assert result.exit_code == 0, result.output
    assert _found(json.loads(result.stdout)["warnings"]) == [
        ("people", "#2", "email", 1),
        ("people", "#3", "email", 1),
    ]
    counted = [w for w in json.loads(document.read_text())["warnings"] if w["code"] in FOUND]
    assert sorted(w["column"] for w in counted) == ["#2", "#3"]
    assert "withheld" not in result.stdout


def test_a_table_name_the_display_rule_withholds_is_shown_by_position() -> None:
    names = ["first people", "second people"]
    config = {
        "tables": [
            {"name": n, "columns": [{"name": "a", "strategy": "passthrough"}]} for n in names
        ],
        "targets": {n: {"type": "file", "format": "csv", "path": f"{n}.csv"} for n in names},
    }
    counter = UnmaskedCounter(config)
    for name in names:
        counter.observe(name, pa.table({"a": [MAIL]}))
    ctx = SimpleNamespace(_unmasked=counter, config_dict=config, _sink=None, sample=None)

    found = unmasked_warnings(ctx)

    assert sorted((w["table"], w["column"]) for w in found) == [("#1", "a"), ("#2", "a")]


def _failures() -> list[type[BaseException]]:
    import pyarrow as pa
    from decoy_engine.errors import ConfigError

    return [
        pa.ArrowInvalid,
        pa.ArrowNotImplementedError,
        pa.ArrowCapacityError,
        ConfigError,
        MemoryError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
    ]


@pytest.mark.parametrize("failure", _failures(), ids=lambda f: f.__name__)
def test_a_failure_the_count_can_meet_ends_the_count_and_not_the_write(
    monkeypatch: pytest.MonkeyPatch, failure: type[BaseException]
) -> None:
    config = {"tables": [{"name": "t", "columns": [_keep("a")]}], "targets": {"t": {}}}
    counter = UnmaskedCounter(config)
    counter._asked[("t", ("a",))] = [(0, "a")]  # the column is known to go out unmasked

    def refuse(_values: object) -> dict:
        raise failure("no")

    monkeypatch.setattr("decoy_engine.detection.count_holding_rows", refuse)
    counter.observe("t", pa.table({"a": ["x"]}))
    assert counter.failed and counter.rows == {}


def test_a_fault_of_the_run_is_not_hidden_by_the_count(monkeypatch: pytest.MonkeyPatch) -> None:
    config = {"tables": [{"name": "t", "columns": [_keep("a")]}], "targets": {"t": {}}}
    counter = UnmaskedCounter(config)
    counter._asked[("t", ("a",))] = [(0, "a")]

    def broken(_values: object) -> dict:
        raise RuntimeError("a bug")

    monkeypatch.setattr("decoy_engine.detection.count_holding_rows", broken)
    with pytest.raises(RuntimeError):
        counter.observe("t", pa.table({"a": ["x"]}))
