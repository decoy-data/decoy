"""A new column made from a column that Decoy changes or removes needs its own entry.

`validate` and `run` refuse it and name the table and the column. With `passthrough` the run
keeps the values and both commands say so, once for each column.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_WARNINGS
from tests.csv_sources import csv_source

runner = CliRunner()
REFUSED = "derived_column_needs_entry"
NOTICE = "derived_passthrough_of_hidden"
ROWS = "id,email,name\n1,ada@example.org,Ada\n2,bo@example.org,Bo\n"
KEEP = {"name": "id", "strategy": "passthrough"}
MASKED = [KEEP, {"name": "email", "strategy": "redact"}, {"name": "name", "strategy": "redact"}]


def _derive(column: str, expression: str) -> dict:
    return {"op": "derive", "column": column, "expression": expression}


def _passthrough(column: str, **more: str) -> dict:
    return {"name": column, "strategy": "passthrough", **more}


def _yaml(folder: Path, columns: list, transforms: list, **extra: object) -> Path:
    (folder / "in.csv").write_text(ROWS, encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"people": csv_source(folder / "in.csv")},
        "tables": [{"name": "people", "columns": columns, "transforms": transforms}],
        "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
        **extra,
    }
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _decoy(folder: Path, *lines: str) -> Path:
    (folder / "in.csv").write_text(ROWS, encoding="utf-8")
    path = folder / "p.decoy"
    body = "".join(f"    {line}\n" for line in lines)
    path.write_text(
        "decoy 1\n\npipeline {\n  seed 3\n"
        '  mask people from csv("in.csv", header: true) to csv("out.csv") {\n'
        f"{body}  }}\n}}\n",
        encoding="utf-8",
    )
    return path


def _language(folder: Path, kept: str) -> Path:
    return _decoy(folder, "contact = email", "email : redact", "name  : redact", f"keep {kept}")


def _refusing(folder: Path, case: str) -> tuple[Path, str]:
    """A pipeline that must be refused, and the column it must name."""
    if case == "direct":
        return _yaml(folder, MASKED, [_derive("contact", "email")]), "contact"
    if case == "chain":
        ops = [_derive("b", "email"), _derive("c", "b"), {"op": "drop_column", "columns": ["b"]}]
        return _yaml(folder, MASKED, ops), "c"
    if case == "dropped_source":
        ops = [_derive("copy", "email"), {"op": "drop_column", "columns": ["email"]}]
        return _yaml(folder, [KEEP, {"name": "name", "strategy": "redact"}], ops), "copy"
    if case == "linked_key":
        (folder / "kids.csv").write_text("parent\n1\n2\n", encoding="utf-8")
        path = _yaml(folder, MASKED, [_derive("copy", "id")])
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        config["sources"]["kids"] = csv_source(folder / "kids.csv")
        config["tables"].append({"name": "kids", "columns": [_passthrough("parent")]})
        config["targets"]["kids"] = {"type": "file", "format": "csv", "path": "kids.out.csv"}
        config["relationships"] = [
            {
                "parent": {"table": "people", "columns": ["id"]},
                "children": [{"table": "kids", "columns": ["parent"]}],
                "orphan_policy": "preserve",
            }
        ]
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        return path, "copy"
    return _language(folder, "id"), "contact"


def _noticing(folder: Path, form: str) -> Path:
    if form == "decoy":
        return _language(folder, "id, contact")
    columns = [*MASKED, _passthrough("contact"), _passthrough("who")]
    return _yaml(folder, columns, [_derive("contact", "email"), _derive("who", "name")])


def _invoke(command: str, pipeline: Path, *flags: str):
    native = ["--no-native"] if command == "run" else []
    return runner.invoke(app, [command, str(pipeline), *native, *flags])


def _flat(text: str) -> str:
    return " ".join(text.split())


CASES = ["direct", "chain", "dropped_source", "linked_key", "language"]


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("case", CASES)
def test_the_refusal_names_the_table_and_the_column(
    tmp_path: Path, case: str, command: str, flags: tuple[str, ...]
) -> None:
    pipeline, column = _refusing(tmp_path, case)

    result = _invoke(command, pipeline, *flags)

    assert result.exit_code == 1, result.output
    assert f"At table 'people', column '{column}'" in _flat(result.output)
    if flags:
        assert REFUSED in result.stdout
    assert not list(tmp_path.rglob("out.csv"))
    assert "ada@example.org" not in result.output


@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_typed_passthrough_column_stays_free(tmp_path: Path, command: str) -> None:
    columns = [
        *MASKED[1:],
        _passthrough(
            "id",
            logical_type="integer",
            parse_format={"id": "integer/ascii/v1", "signed": True, "bit_width": 32},
        ),
    ]
    pipeline = _yaml(tmp_path, columns, [_derive("twice", "id * 2")])

    result = _invoke(command, pipeline, "--json")

    assert result.exit_code == 0, result.output
    assert REFUSED not in result.stdout and NOTICE not in result.stdout


def _noticed_columns(form: str) -> list[str]:
    return ["contact"] if form == "decoy" else ["contact", "who"]


@pytest.mark.parametrize("form", ["yaml", "decoy"])
def test_validate_says_the_notice_once_for_each_column(tmp_path: Path, form: str) -> None:
    pipeline = _noticing(tmp_path, form)

    machine = _invoke("validate", pipeline, "--json")
    human = _invoke("validate", pipeline)

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    messages = [m for m in json.loads(machine.stdout)["messages"] if m["code"] == NOTICE]
    assert [m["severity"] for m in messages] == ["warning"] * len(_noticed_columns(form))
    for column in _noticed_columns(form):
        place = f"At table 'people', column '{column}'"
        assert sum(place in m["message"] for m in messages) == 1
        assert _flat(human.output).count(place) == 1


@pytest.mark.parametrize("form", ["yaml", "decoy"])
def test_run_says_the_notice_once_for_each_column(tmp_path: Path, form: str) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    pipeline = _noticing(tmp_path, form)
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"

    machine = _invoke(
        "run", pipeline, "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _invoke("run", pipeline)

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    wanted = sorted(_noticed_columns(form))
    for found in (
        json.loads(machine.stdout)["warnings"],
        json.loads(machine.stdout)["result"]["warnings"],
        json.loads(evidence.read_text(encoding="utf-8"))["warnings"],
        json.loads(document.read_text(encoding="utf-8"))["warnings"],
    ):
        assert sorted(w["column"] for w in found if w["code"] == NOTICE) == wanted
    for column in wanted:
        assert human.output.count(f"{NOTICE} (table people, column {column})") == 1
        assert f"At table 'people', column '{column}'" not in _flat(human.output)
    assert "pre-run warning" not in human.output


FREE = {
    "rule": ("contact = email", "email, name : redact", "contact : redact", "keep id"),
    "from_kept": ("twice = id", "email, name : redact", "keep id"),
    "dropped_target": ("contact = email", "drop contact", "email, name : redact", "keep id"),
}


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("case", sorted(FREE))
def test_a_new_column_that_needs_nothing_more_passes(
    tmp_path: Path, case: str, command: str
) -> None:
    result = _invoke(command, _decoy(tmp_path, *FREE[case]), "--json")

    assert result.exit_code == 0, result.output
    assert REFUSED not in result.stdout and NOTICE not in result.stdout


NEW_NAME = "use a new name for the new column and give it a rule or keep"


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_dropped_name_made_again_is_told_to_use_a_new_name(
    tmp_path: Path, command: str, flags: tuple[str, ...]
) -> None:
    pipeline = _decoy(tmp_path, "drop email", "email = name", "name : redact", "keep id")

    result = _invoke(command, pipeline, *flags)

    assert result.exit_code == 1, result.output
    assert "At table 'people', column 'email'" in _flat(result.output)
    assert NEW_NAME in _flat(result.output)
    assert "Give it a rule" not in result.output


@pytest.mark.parametrize("command", ["validate", "run"])
def test_the_refusal_says_what_to_add(tmp_path: Path, command: str) -> None:
    pipeline, _column = _refusing(tmp_path, "language")

    output = _flat(_invoke(command, pipeline).output)

    assert "Give it a rule, or `passthrough` (`keep` in a .decoy file)" in output
    assert NEW_NAME not in output


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
def test_a_name_the_engine_refuses_while_noting_is_a_config_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]
) -> None:
    # The module the gate imports from: another test may have imported the engine again.
    verification = importlib.import_module("decoy_engine.verification")
    PipelineConfigError = importlib.import_module("decoy_engine.config").PipelineConfigError

    def refuse(config: object) -> tuple:
        raise PipelineConfigError("A table name and a derived column name must each be text.")

    monkeypatch.setattr(verification, "derived_target_notices", refuse)

    result = _invoke("validate", _noticing(tmp_path, "yaml"), *flags)

    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    if flags:
        messages = json.loads(result.stdout)["messages"]
        assert [(m["severity"], m["code"]) for m in messages] == [
            ("error", "pipeline.validation_error")
        ]
    else:
        assert "pipeline validation failed" in result.output


def _named(folder: Path, table: str, columns: list, transforms: list, **extra: object) -> Path:
    """The pipeline of `_yaml` with its one table named `table`."""
    path = _yaml(folder, columns, transforms, **extra)
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["tables"][0]["name"] = table
    config["sources"] = {table: config["sources"]["people"]}
    config["targets"] = {table: config["targets"]["people"]}
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


REMADE = [{"op": "drop_column", "columns": ["email"]}, _derive("email", "name")]


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("table", ["people", "people west"])
def test_the_dropped_name_is_found_whatever_the_table_is_called(
    tmp_path: Path, table: str, command: str
) -> None:
    columns = [KEEP, {"name": "name", "strategy": "redact"}]

    result = _invoke(command, _named(tmp_path, table, columns, REMADE), "--json")

    assert result.exit_code == 1, result.output
    assert REFUSED in result.stdout and NEW_NAME in _flat(result.stdout)


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize("table", ["people", "people west"])
def test_the_config_repaired_as_the_hint_says_passes(
    tmp_path: Path, table: str, command: str
) -> None:
    columns = [KEEP, {"name": "name", "strategy": "redact"}, _passthrough("contact")]
    repaired = [REMADE[0], _derive("contact", "name")]

    result = _invoke(command, _named(tmp_path, table, columns, repaired), "--json")

    assert result.exit_code == 0, result.output
    assert REFUSED not in result.stdout


SPACED = "contact copy"
WITHHELD = "<withheld>"


def test_the_notice_shows_a_withheld_name_the_same_way_everywhere(tmp_path: Path) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    columns = [*MASKED, _passthrough(SPACED)]
    pipeline = _named(tmp_path, "people west", columns, [_derive(SPACED, "email")])
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"

    checked = _invoke("validate", pipeline, "--json")
    machine = _invoke(
        "run", pipeline, "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _invoke("run", pipeline)

    assert (checked.exit_code, machine.exit_code, human.exit_code) == (0, 0, 0), machine.output
    said = [m["message"] for m in json.loads(checked.stdout)["messages"] if m["code"] == NOTICE]
    assert len(said) == 1 and f"table '{WITHHELD}', column '{WITHHELD}'" in said[0]
    assert f"{NOTICE} (table {WITHHELD}, column {WITHHELD})" in human.output
    for found in (
        json.loads(machine.stdout)["warnings"],
        json.loads(machine.stdout)["result"]["warnings"],
        json.loads(evidence.read_text(encoding="utf-8"))["warnings"],
        json.loads(document.read_text(encoding="utf-8"))["warnings"],
    ):
        notices = [w for w in found if w["code"] == NOTICE]
        assert [w["column"] for w in notices] == [WITHHELD]
        assert SPACED not in json.dumps(notices) and "people west" not in json.dumps(notices)


LITERAL = "zq-literal-7731"


def test_text_written_in_an_expression_is_shown_nowhere(tmp_path: Path) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    ops = [_derive("contact", f"email + '{LITERAL}'")]
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    record = ["--evidence-out", str(evidence), "--result", str(document)]

    for columns, code in ((MASKED, 1), ([*MASKED, _passthrough("contact")], 0)):
        pipeline = _yaml(tmp_path, columns, ops)
        for command, flags in (("validate", []), ("run", record)):
            for form in ([], ["--json"]):
                result = _invoke(command, pipeline, *form, *flags)
                assert result.exit_code == code, result.output
                assert LITERAL not in result.output
    assert LITERAL not in evidence.read_text(encoding="utf-8")
    assert LITERAL not in document.read_text(encoding="utf-8")


def test_another_pre_run_warning_keeps_its_count_and_its_exit(tmp_path: Path) -> None:
    taken = tmp_path / "taken.csv"
    taken.write_text("id\n", encoding="utf-8")
    target = {"people": {"type": "file", "format": "csv", "path": str(taken)}}
    columns = [*MASKED, _passthrough("contact")]
    pipeline = _yaml(tmp_path, columns, [_derive("contact", "email")], targets=target)

    checked = _invoke("validate", pipeline, "--json")
    strict = _invoke("validate", pipeline, "--fail-on-warning")
    ran = _invoke("run", pipeline)

    codes = [m["code"] for m in json.loads(checked.stdout)["messages"]]
    assert len(codes) == 2 and codes.count(NOTICE) == 1
    assert (checked.exit_code, ran.exit_code) == (0, 0), ran.output
    assert strict.exit_code == EXIT_WARNINGS, strict.output
    assert "1 pre-run warning(s)" in _flat(ran.output)


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_refusal_with_no_problem_list_still_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, flags: tuple[str, ...]
) -> None:
    layers = importlib.import_module("decoy.cli.gate._layers")
    refusal = importlib.import_module("decoy_engine.config").PipelineConfigError

    def refuse(raw: object) -> None:
        raise refusal("A refusal that lists no problem.")

    monkeypatch.setattr(layers, "validated_dump", refuse)

    result = _invoke(command, _yaml(tmp_path, MASKED, []), *flags)

    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "pipeline validation failed" in result.output
    if flags:
        assert "pipeline.validation_error" in result.stdout
    assert not list(tmp_path.rglob("out.csv"))
