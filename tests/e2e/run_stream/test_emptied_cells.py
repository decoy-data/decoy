"""A run says how many cells it emptied, for each column and for each reason."""

from __future__ import annotations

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


def _rows(bad: int, words: int) -> str:
    return "id,qty,age\n" + "".join(
        f"{i},{BAD if i < bad else i},{WORD if i < words else i}\n" for i in range(10)
    )


def _pipeline(
    folder: Path, route: str, bad: int = 3, words: int = 2, table: str = "people"
) -> Path:
    (folder / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    names = [table, "orders"] if route == "linked" else [table]
    config: dict = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {},
        "tables": [],
        "targets": {},
    }
    for name in names:
        (folder / f"{name}.csv").write_text(_rows(bad, words), encoding="utf-8")
        config["sources"][name] = csv_source(folder / f"{name}.csv")
        config["tables"].append(
            {"name": name, "columns": _columns("hash" if route == "linked" else "passthrough")}
        )
        config["targets"][name] = {
            "type": "file",
            "format": "csv",
            "path": str(folder / f"{name}.out.csv"),
        }
    if route == "linked":
        config["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
        config["relationships"] = [
            {
                "parent": {"table": table, "columns": ["id"]},
                "children": [{"table": "orders", "columns": ["id"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ]
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _run(pipeline: Path, route: str, *flags: str):
    chunked = ["--chunked", "--chunk-size", "3"] if route == "chunked" else []
    return runner.invoke(app, ["run", str(pipeline), "--no-native", *chunked, *flags])


def _found(entries: list[dict], count_of) -> dict:
    return {
        (e["code"], e["table"], e["column"]): count_of(e)
        for e in entries
        if e["code"] in (ON_ERROR, BY_WORD)
    }


def _wanted(tables: list[str]) -> dict:
    return {
        key: count
        for table in tables
        for key, count in {(ON_ERROR, table, "qty"): 3, (BY_WORD, table, "age"): 2}.items()
    }


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("route", ["plain", "chunked", "linked"])
def test_every_surface_says_how_many_cells_were_emptied(tmp_path: Path, route: str) -> None:
    pipeline = _pipeline(tmp_path, route)
    evidence, document = tmp_path / "evidence.json", tmp_path / "result.json"
    wanted = _wanted(["people", "orders"] if route == "linked" else ["people"])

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
    assert {
        (w["code"], w["detail"]["table"], w["column"]): w["detail"]["cells"]
        for w in manifest
        if w["code"] in (ON_ERROR, BY_WORD)
    } == wanted
    text = " ".join(human.output.split())
    assert "table people, column qty: 3 cells were emptied" in text
    assert "Note: table people, column age: 2 cells were emptied by sentinel_to_null" in text
    # The notes are not counted as warnings.
    assert f"Warnings: {sum(w['code'] != BY_WORD for w in payload['warnings'])}" in text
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
