"""A run says how many cells it emptied, for each column and for each reason."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner()
ON_ERROR = "cells_emptied"
BY_WORD = "sentinel_cells_emptied"
BAD = "zz-unreadable"
WORD = "NOVALUE"
INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}


def _columns(key: str = "passthrough") -> list[dict]:
    identifier = {"name": "id", "strategy": key}
    if key == "hash":
        identifier["namespace"] = "k"
    return [
        identifier,
        {"name": "qty", "strategy": "passthrough", "error_policy": "null", **INTEGER},
        {
            "name": "age",
            "strategy": "passthrough",
            **INTEGER,
            "sentinel_to_null": {"id": "sentinel/exact/v1", "values": [WORD]},
        },
    ]


# Rows on both sides of a chunk boundary (three rows to a chunk). `orders` gets one more bad row,
# so no two tables have the same numbers.
BAD_ROWS = (2, 3, 7, 8)
WORD_ROWS = (1, 5, 6)


def _rows(bad: int, words: int) -> str:
    unreadable, listed = BAD_ROWS[:bad], WORD_ROWS[:words]
    return "id,qty,age\n" + "".join(
        f"{i},{BAD if i in unreadable else i},{WORD if i in listed else i}\n" for i in range(10)
    )


def _pipeline(
    folder: Path, route: str, bad: int = 3, words: int = 2, table: str = "people"
) -> Path:
    (folder / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    linked = route in ("linked", "sequential")
    names = [table, "orders"] if linked else [table]
    config: dict = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {},
        "tables": [],
        "targets": {},
    }
    for name in names:
        more = 1 if name == "orders" else 0
        (folder / f"{name}.csv").write_text(_rows(bad + more, words), encoding="utf-8")
        config["sources"][name] = csv_source(folder / f"{name}.csv")
        config["tables"].append(
            {"name": name, "columns": _columns("hash" if linked else "passthrough")}
        )
        config["targets"][name] = {
            "type": "file",
            "format": "csv",
            "path": str(folder / f"{name}.out.csv"),
        }
    if linked:
        config["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
        config["relationships"] = [
            {
                "parent": {"table": table, "columns": ["id"]},
                "children": [{"table": "orders", "columns": ["id"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ]
    if route == "sequential":  # a declared key column is cast before the join
        for entry in config["tables"]:
            entry["columns"][0].update(INTEGER)
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _run(pipeline: Path, route: str, *flags: str):
    chunked = ["--chunked", "--chunk-size", "3"] if route == "chunked" else []
    return runner.invoke(app, ["run", str(pipeline), "--no-native", *chunked, *flags])


def _found(entries: list[dict], count_of) -> list[tuple]:
    """Every count entry, so a second copy of one shows."""
    return sorted(
        (e["code"], e["table"] or "", e["column"] or "", count_of(e))
        for e in entries
        if e["code"] in (ON_ERROR, BY_WORD)
    )


def _wanted(tables: list[str]) -> list[tuple]:
    found = []
    for table in tables:
        bad = 4 if table == "orders" else 3
        found += [(ON_ERROR, table, "qty", bad), (BY_WORD, table, "age", 2)]
    return sorted(found)


def _lines(output: str) -> list[str]:
    """The terminal lines that name an emptied count, as printed."""
    return sorted(line.strip() for line in output.splitlines() if "emptied" in line)


def _line(code: str, table: str, column: str, count: int) -> str:
    cells = "1 cell was" if count == 1 else f"{count} cells were"
    at = f"table {table}, column {column}: {cells} emptied"
    if code == BY_WORD:
        return f"Note: {at} by sentinel_to_null"
    return f"{at} because the value did not fit the declared type (error_policy null)"


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("route", ["plain", "chunked", "linked", "sequential"])
def test_every_surface_says_how_many_cells_were_emptied(tmp_path: Path, route: str) -> None:
    pipeline = _pipeline(tmp_path, route)
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    wanted = _wanted(["people", "orders"] if route in ("linked", "sequential") else ["people"])

    machine = _run(
        pipeline, route, "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _run(pipeline, route)

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    payload = json.loads(machine.stdout)
    assert _found(payload["warnings"], lambda w: w["detail"]["cells"]) == wanted
    for found in (payload["result"]["warnings"], json.loads(document.read_text())["warnings"]):
        assert _found(found, lambda w: w["count"]) == wanted
    manifest = json.loads(evidence.read_text(encoding="utf-8"))["warnings"]
    listed = [
        {"code": w["code"], "table": w["detail"]["table"], "column": w["column"], **w["detail"]}
        for w in manifest
        if w["code"] in (ON_ERROR, BY_WORD)
    ]
    assert _found(listed, lambda w: w["cells"]) == wanted
    if route == "sequential":
        assert payload["result"]["route"]["execution_mode"] == "sequential"
    assert _lines(human.output) == sorted(_line(*entry) for entry in wanted)
    # The notes are not counted as warnings.
    loud = sum(w["code"] != BY_WORD for w in payload["warnings"])
    assert f"Warnings: {loud}" in human.output
    for output in (machine.output, human.output, evidence.read_text(), document.read_text()):
        assert BAD not in output and WORD not in output


def test_a_listed_word_alone_is_a_note_and_no_warning(tmp_path: Path) -> None:
    result = _run(_pipeline(tmp_path, "plain", bad=0, words=1), "plain")

    text = " ".join(result.output.split())
    assert result.exit_code == 0, result.output
    assert "column age: 1 cell was emptied by sentinel_to_null" in text
    assert "Warnings" not in text


def test_a_run_that_empties_nothing_says_nothing(tmp_path: Path) -> None:
    result = _run(_pipeline(tmp_path, "plain", bad=0, words=0), "plain", "--json")

    assert result.exit_code == 0, result.output
    assert ON_ERROR not in result.stdout and BY_WORD not in result.stdout


def test_a_withheld_name_stays_withheld(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, "plain", table="people west")
    document = tmp_path / "result.json"

    result = _run(pipeline, "plain", "--json", "--result", str(document))

    assert result.exit_code == 0, result.output
    emptied = [w for w in json.loads(result.stdout)["warnings"] if w["code"] == ON_ERROR]
    assert [(w["table"], w["column"]) for w in emptied] == [("<withheld>", "qty")]
    assert "people west" not in json.dumps(json.loads(document.read_text())["warnings"])


def test_both_reasons_on_one_column_are_counted_apart(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, "plain", bad=0, words=0)
    rows = "id,qty,age\n" + "".join(
        f"{i},{BAD if i < 3 else (WORD if i < 5 else i)},{i}\n" for i in range(10)
    )
    (tmp_path / "people.csv").write_text(rows, encoding="utf-8")
    config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    config["tables"][0]["columns"][1]["sentinel_to_null"] = {
        "id": "sentinel/exact/v1",
        "values": [WORD],
    }
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    result = _run(pipeline, "plain", "--json")

    assert result.exit_code == 0, result.output
    assert _found(json.loads(result.stdout)["warnings"], lambda w: w["detail"]["cells"]) == [
        (ON_ERROR, "people", "qty", 3),
        (BY_WORD, "people", "qty", 2),
    ]


def test_quiet_says_nothing_and_still_records_the_counts(tmp_path: Path) -> None:
    document = tmp_path / "result.json"

    result = _run(_pipeline(tmp_path, "plain"), "plain", "--quiet", "--result", str(document))

    assert result.exit_code == 0, result.output
    assert "emptied" not in result.output
    assert _found(json.loads(document.read_text())["warnings"], lambda w: w["count"]) == _wanted(
        ["people"]
    )


def _fails(*_args: object, **_kwargs: object) -> None:
    raise OSError("the step after the engine failed")


AFTER_THE_ENGINE = {
    "refused": ("decoy.cli.run._execute", "refuse_missing_targets"),
    "publish_failed": ("decoy.cli.io", "DeliverySink.deliver"),
}


def _break(monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    module, name = AFTER_THE_ENGINE[step]
    owner = importlib.import_module(module)
    *path, attribute = name.split(".")
    for part in path:
        owner = getattr(owner, part)
    monkeypatch.setattr(owner, attribute, _fails)


def _assert_no_counts(result, document: Path, evidence: Path) -> None:
    assert ON_ERROR not in result.stdout and BY_WORD not in result.stdout, result.stdout
    for record in (document, evidence):
        if record.is_file():
            text = record.read_text(encoding="utf-8")
            assert ON_ERROR not in text and BY_WORD not in text, record.name


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
@pytest.mark.parametrize("step", sorted(AFTER_THE_ENGINE))
def test_a_run_that_publishes_nothing_reports_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, flags: tuple[str, ...]
) -> None:
    pipeline = _pipeline(tmp_path, "plain")
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    _break(monkeypatch, step)

    result = _run(
        pipeline, "plain", "--evidence-out", str(evidence), "--result", str(document), *flags
    )

    assert result.exit_code != 0, result.output
    assert not list(tmp_path.rglob("people.out.csv"))
    assert "emptied" not in result.output
    _assert_no_counts(result, document, evidence)


@pytest.mark.parametrize("sample", [True, False], ids=["sample", "run_folder"])
@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
def test_a_withheld_delivery_reports_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...], sample: bool
) -> None:
    pipeline = _pipeline(tmp_path, "plain")
    document = tmp_path / "result.json"
    deliver = importlib.import_module("decoy.cli.run._deliver")
    monkeypatch.setattr(deliver, "_gate_withholds", lambda ctx: True)
    asked = ["--sample", "10"] if sample else []

    result = _run(pipeline, "plain", "--result", str(document), *asked, *flags)

    assert result.exit_code != 0, result.output
    assert "emptied" not in result.output
    _assert_no_counts(result, document, tmp_path / "evidence.json")
    for record in tmp_path.rglob("objects/*/*"):
        assert ON_ERROR not in record.read_text(errors="replace")


def test_a_sample_that_is_kept_reports_its_counts(tmp_path: Path) -> None:
    result = _run(_pipeline(tmp_path, "plain"), "plain", "--sample", "10", "--json")

    assert result.exit_code == 0, result.output
    assert _found(json.loads(result.stdout)["warnings"], lambda w: w["detail"]["cells"])


def _unnamed(folder: Path, hidden: dict, cell: str) -> Path:
    """`qty` with three bad cells beside a column the engine leaves out of its counts by name."""
    path = _pipeline(folder, "plain", words=0)
    rows = "id,qty,age,rate/hour\n" + "".join(
        f"{i},{BAD if i < 3 else i},{i},{cell if i < 2 else i}\n" for i in range(10)
    )
    (folder / "people.csv").write_text(rows, encoding="utf-8")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["tables"][0]["columns"].append(
        {"name": "rate/hour", "strategy": "passthrough", **INTEGER, **hidden}
    )
    config["sources"]["people"] = csv_source(folder / "people.csv")
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


UNNAMED = "2 cells were emptied in columns whose names are not shown"
HIDDEN = {
    "error_policy": ({"error_policy": "null"}, BAD),
    "listed_word": ({"sentinel_to_null": {"id": "sentinel/exact/v1", "values": [WORD]}}, WORD),
}


@pytest.mark.parametrize("reason", sorted(HIDDEN))
def test_cells_of_a_column_with_no_shown_name_are_counted_without_it(
    tmp_path: Path, reason: str
) -> None:
    pipeline = _unnamed(tmp_path, *HIDDEN[reason])
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"

    machine = _run(
        pipeline, "plain", "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _run(pipeline, "plain")

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    wanted = sorted([(ON_ERROR, "people", "qty", 3), (ON_ERROR, "", "", 2)])
    payload = json.loads(machine.stdout)
    assert _found(payload["warnings"], lambda w: w["detail"]["cells"]) == wanted
    assert _found(json.loads(document.read_text())["warnings"], lambda w: w["count"]) == wanted
    emptied = [w for w in json.loads(evidence.read_text())["warnings"] if w["code"] == ON_ERROR]
    assert sorted(w["detail"]["cells"] for w in emptied) == [2, 3]
    assert _lines(human.output) == sorted([UNNAMED, _line(ON_ERROR, "people", "qty", 3)])
    for warnings in (payload["warnings"], payload["result"]["warnings"], emptied):
        assert "rate/hour" not in json.dumps([w for w in warnings if w["code"] == ON_ERROR])


def _two(folder: Path, *, targets: tuple, clean: str = "", unnamed: bool = False) -> Path:
    """`people` and `orders`. `targets` are the tables that are written, `clean` is a table with
    nothing to empty, and `unnamed` adds the column the engine leaves out by name to `orders`."""
    path = _pipeline(folder, "plain")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    columns = _columns()
    header, rows = "id,qty,age", _rows(3, 2)
    if unnamed:
        columns = [*columns, {"name": "rate/hour", "strategy": "passthrough", **INTEGER}]
        columns[-1]["error_policy"] = "null"
        header = "id,qty,age,rate/hour"
        rows = "id,qty,age\n" + rows.split("\n", 1)[1]
        rows = "".join(f"{line},{BAD}\n" for line in rows.splitlines()[1:])
        rows = f"{header}\n{rows}"
    (folder / "orders.csv").write_text(rows, encoding="utf-8")
    config["sources"]["orders"] = csv_source(folder / "orders.csv")
    config["tables"].append({"name": "orders", "columns": columns})
    config["targets"] = {
        name: {"type": "file", "format": "csv", "path": str(folder / f"{name}.out.csv")}
        for name in targets
    }
    if clean:
        (folder / f"{clean}.csv").write_text(_rows(0, 0), encoding="utf-8")
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("unnamed", [False, True], ids=["named", "unnamed"])
def test_a_table_that_is_not_written_is_not_counted(tmp_path: Path, unnamed: bool) -> None:
    pipeline = _two(tmp_path, targets=("people",), clean="people", unnamed=unnamed)
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"

    machine = _run(
        pipeline, "plain", "--json", "--evidence-out", str(evidence), "--result", str(document)
    )
    human = _run(pipeline, "plain")

    assert (machine.exit_code, human.exit_code) == (0, 0), machine.output + human.output
    assert not list(tmp_path.rglob("orders.out.csv"))
    assert "emptied" not in human.output
    _assert_no_counts(machine, document, evidence)


def test_a_written_table_keeps_its_counts_beside_one_without_a_target(tmp_path: Path) -> None:
    result = _run(_two(tmp_path, targets=("people",)), "plain", "--json")

    assert result.exit_code == 0, result.output
    found = _found(json.loads(result.stdout)["warnings"], lambda w: w["detail"]["cells"])
    assert found == _wanted(["people"])


@pytest.mark.parametrize("unnamed", [False, True], ids=["named", "unnamed"])
@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["human", "json"])
def test_a_second_table_that_fails_to_publish_leaves_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...], unnamed: bool
) -> None:
    pipeline = _two(tmp_path, targets=("people", "orders"), clean="people", unnamed=unnamed)
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    # Targets inside a run folder, published one at a time where the strict route is not available.
    config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    for name, target in config["targets"].items():
        target["path"] = f"{name}.out.csv"
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    delivery = importlib.import_module("decoy.cli.io._delivery")
    monkeypatch.setattr(delivery, "strict_route", lambda root: False)
    publish = delivery.publish_one

    def second_fails(target, outcome, **kwargs: object) -> None:
        if str(target.path).endswith("orders.out.csv"):
            raise OSError("the second table cannot be published")
        publish(target, outcome, **kwargs)

    monkeypatch.setattr(delivery, "publish_one", second_fails)
    result = _run(
        pipeline,
        "plain",
        "--evidence-out",
        str(evidence),
        "--result",
        str(document),
        *flags,
    )

    assert result.exit_code != 0, result.output
    assert list(tmp_path.rglob("people.out.csv")), "the first table was published"
    assert not list(tmp_path.rglob("orders.out.csv"))
    assert "emptied" not in result.output
    _assert_no_counts(result, document, evidence)


def test_a_failure_after_every_table_is_written_leaves_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path, "plain")
    config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    config["targets"]["people"]["path"] = "people.out.csv"
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    # Where evidence is written after the outputs, a write that fails ends a published run.
    delivery = importlib.import_module("decoy.cli.io._delivery")
    monkeypatch.setattr(delivery, "strict_route", lambda root: False)
    writing = importlib.import_module("decoy.cli.run._evidence")
    write = writing._put
    monkeypatch.setattr(writing, "_put", lambda path, data: write(tmp_path, data))

    result = _run(
        pipeline, "plain", "--json", "--evidence-out", str(evidence), "--result", str(document)
    )

    assert result.exit_code == 3, result.output
    assert list(tmp_path.rglob("people.out.csv")), "the table was published"
    assert json.loads(document.read_text(encoding="utf-8"))["tables"]
    _assert_no_counts(result, document, evidence)


def test_more_columns_than_the_result_document_lists_still_give_a_result_file(
    tmp_path: Path,
) -> None:
    columns = [
        {"name": f"c{i}", "strategy": "passthrough", "error_policy": "null", **INTEGER}
        for i in range(300)
    ]
    header = ",".join(c["name"] for c in columns)
    (tmp_path / "wide.csv").write_text(f"{header}\n{','.join([BAD] * 300)}\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"wide": csv_source(tmp_path / "wide.csv")},
        "tables": [{"name": "wide", "columns": columns}],
        "targets": {
            "wide": {"type": "file", "format": "csv", "path": str(tmp_path / "wide.out.csv")}
        },
    }
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    document = tmp_path / "result.json"

    result = _run(pipeline, "plain", "--result", str(document))

    assert result.exit_code == 0, result.output
    listed = json.loads(document.read_text(encoding="utf-8"))["warnings"]
    assert sum(w["count"] for w in listed if w["code"] == ON_ERROR) == 300
