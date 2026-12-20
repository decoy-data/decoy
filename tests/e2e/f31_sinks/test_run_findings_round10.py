"""Round 10 of the F31 `decoy run` output: one restricted output entry on every run route.

Rules consulted: universal, testing, cross-cutting-concerns.

Each case plants an operand (a credential URL as a table key, a result file named like the only
member) and resolves every lookup the run prints to the file it published.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.e2e.f31_sinks.test_run_failure_origins import _config, _held, _project, _run, _write
from tests.e2e.f31_sinks.test_run_findings_round9 import _leaky_config, _library_project

PW = "DECOY_CANARY_F31_R10_4K7Q"
URL = f"https://user:prefix.{PW}.suffix@example.org/data"
WITHHELD = "<withheld>"
runner = CliRunner()


def _url_table_config(root: Path, target: str) -> Path:
    """A config whose only table is keyed by a credential URL, with an enforced failing check."""
    src = root / "lin.csv"
    pd.DataFrame({"code": ["AAAAA", "AAA", "BBBBB"]}).to_csv(src, index=False)
    column = {
        "name": "code",
        "strategy": "truncate",
        "provider": "person_email",
        "namespace": "ns",
        "provider_config": {"length": 3},
    }
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {URL: csv_source(src)},
        "tables": [{"name": URL, "columns": [column]}],
        "targets": {URL: {"type": "file", "format": "csv", "path": target}},
    }
    path = root / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


# -- A: one restricted entry, typed, on completion and in the human table ---------------------


def test_a_credential_table_key_reaches_neither_completion_json_nor_the_human_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = _url_table_config(tmp_path, "rows.csv")
    # The evidence file is named like the target leaf, so the path is withheld and the lookup
    # alone has to find the file.
    args = ["run", cfg.name, "--check-output-enforce", "--out-dir", "outd"]
    args += ["--evidence-out", "rows.csv"]
    result = runner.invoke(app, [*args, "--json"])
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    # The quality report names the config's own tables; this case is the output entry and rows.
    assert PW not in json.dumps([body["outputs"], body["tables"]])
    (entry,) = body["outputs"]
    assert entry["table"] == WITHHELD and entry["path"] == WITHHELD
    # A value-free selector: the position of the declared target, never the key.
    assert entry["location"] == {"kind": "target", "index": "0", "root": "out_dir"}
    assert all(t["name"] == WITHHELD for t in body["tables"])
    assert (tmp_path / "outd" / "rows.csv").is_file()
    human = runner.invoke(app, args)
    assert human.exit_code == 4, human.output
    assert not [ln for ln in human.stdout.splitlines() if PW in ln and " rows " in ln]


def test_a_credential_table_key_resolves_by_index_on_the_exception_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    where = tmp_path / "w"
    where.mkdir()
    cfg = _config(where)
    cfg["sources"] = {URL: cfg["sources"]["t"]}
    cfg["tables"][0]["name"] = URL
    cfg["targets"] = {URL: cfg["targets"]["t"]}
    _write(where / "pipeline.yaml", cfg)
    result, body = _run(monkeypatch, ["pipeline.yaml"], where)
    assert PW not in result.stdout + result.stderr
    (entry,) = body["outputs"]
    assert entry["table"] == WITHHELD
    assert entry["location"]["index"] == "0" and "table" not in entry["location"]
    _held(next((where / "out").glob(f"*/{body['output_location']['run_id']}")))


# -- B: the library outcome is final before either renderer shows it --------------------------


def test_a_withheld_strict_run_names_the_stored_result_in_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    # A relative target in a project run folder: the enforced failure withholds delivery, so no
    # evidence is published and the result record is the only one stored.
    cfg = _leaky_config(root, "leaky.yaml", "lout.csv")
    result = runner.invoke(app, ["run", cfg.name, "--json", "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    library = json.loads(result.stdout)["library"]
    assert library["status"] == "stored" and library["result"], library
    assert "root" not in library
    shown = runner.invoke(
        app, ["library", "show", library["result"], "--json", "--library", str(root / ".decoy")]
    )
    assert shown.exit_code == 0, shown.output
    assert "run-result" in shown.stdout


def test_a_withheld_strict_run_names_the_stored_result_on_the_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    cfg = _leaky_config(root, "leaky.yaml", "lout.csv")
    result = runner.invoke(app, ["run", cfg.name, "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    (line,) = [ln for ln in result.stdout.splitlines() if "Library" in ln]
    assert "result" in line and "not stored" not in line, line


# -- C: the member the discovery picked rides in the lookup whatever the operands say ----------


def test_the_only_member_is_carried_when_a_result_file_has_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path / "proj")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    _, body = _run(monkeypatch, ["--result", "orders.json"], root)
    where = body["output_location"]
    assert (where["pipeline"], where["member"]) == ("member_only", "orders"), where
    _held(root / "out" / "orders" / where["run_id"])


# -- D: a restricted record needs no label, so an unresolvable one cannot fail its store -------


def test_a_restricted_label_is_an_absent_label_not_a_failed_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import LayoutError
    from decoy.cli.run import _context

    def refuse(_config: Path) -> str:
        raise LayoutError("output_path_refused", "the label cannot be resolved")

    monkeypatch.setattr(_context, "pipeline_label", refuse)
    config = tmp_path / "pipeline.yaml"
    ordinary = _context.library_label(config, restricted=False)
    assert ordinary.label is None and ordinary.failed is not None
    restricted = _context.library_label(config, restricted=True)
    assert restricted.label is None and restricted.failed is None
