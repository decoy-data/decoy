"""Round 9 of the F31 `decoy run` output: stored records, withheld leaves, reports and origin tags.

Rules consulted: universal, development-loop, testing, cross-cutting-concerns.

Each case names an operand after a marker (or spells a target like the config stem), reads both
streams and the parsed document, and resolves any lookup to the exact file with its contents.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.e2e.f31_sinks.test_run_failure_origins import (
    _config,
    _held,
    _project,
    _run,
    _write,
)
from tests.e2e.integrity._fixtures import blocked_error, sha256, write_pipeline

MARKER = "f31marker"
runner = CliRunner()
WITHHELD = "<withheld>"


def _leaky_config(root: Path, name: str, target: str) -> Path:
    """A config whose enforced check fails (the `truncate` output still holds its source)."""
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
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [column]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": target}},
    }
    path = root / name
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _library_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = _project(tmp_path / "proj")
    (root / ".git").mkdir()
    monkeypatch.chdir(root)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    return root


# -- 1 and 2: the final library outcome and the stored record --------------------------------


def test_findings_json_names_no_library_root_and_the_stored_record_no_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    cfg = _leaky_config(root, f"{MARKER}_leaky.yaml", str(root / "lout.csv"))
    result = runner.invoke(app, ["run", cfg.name, "--json", "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    library = json.loads(result.stdout)["library"]
    assert library["status"] == "stored" and library["result"]
    assert "root" not in library, library
    # The outer stored record, read back through `library show`, in both modes.
    store = str(root / ".decoy")
    for extra in (["--json"], []):
        args = ["library", "show", library["result"], *extra, "--library", store]
        shown = runner.invoke(app, args)
        assert shown.exit_code == 0, shown.output
        assert "run-result" in shown.stdout
        for text in (shown.stdout, shown.stderr):
            assert MARKER not in text.lower()


def test_findings_human_run_names_no_evidence_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    cfg = _leaky_config(root, f"{MARKER}_leaky.yaml", str(root / "lout.csv"))
    evidence = root / f"{MARKER}_evidence.json"
    result = runner.invoke(
        app, ["run", cfg.name, "--check-output-enforce", "--evidence-out", evidence.name]
    )
    assert result.exit_code == 4, result.output
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    assert "Evidence: written to the --evidence-out file" in result.stdout
    assert evidence.is_file()


# -- 3: one restricted output entry on both terminal paths ------------------------------------


def test_a_completed_findings_run_withholds_a_leaf_that_spells_an_operand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = _leaky_config(tmp_path, "pipeline.yaml", "rows.csv")
    # The evidence file is named like the target leaf, so the leaf spells an operand.
    args = ["run", cfg.name, "--check-output-enforce", "--out-dir", "outd"]
    args += ["--evidence-out", "rows.csv"]
    result = runner.invoke(app, [*args, "--json"])
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    # A string field stays a string, and the lookup resolves the exact table's file.
    assert body["outputs"] == [
        {
            "table": "t",
            "path": WITHHELD,
            "location": {"kind": "target", "table": "t", "root": "out_dir"},
        }
    ]
    assert [t["path"] for t in body["tables"]] == [WITHHELD]
    assert (tmp_path / "outd" / "rows.csv").is_file()
    human = runner.invoke(app, args)
    assert human.exit_code == 4, human.output
    assert "rows.csv" not in human.stdout + human.stderr


def test_an_exception_findings_run_gives_the_same_withheld_string(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    where = tmp_path / "w"
    _write(where / "pipeline.yaml", _config(where))
    _, body = _run(monkeypatch, ["pipeline.yaml", "--evidence-out", "masked.csv"], where)
    (entry,) = body["outputs"]
    assert entry["path"] == WITHHELD
    assert entry["location"] == {"kind": "target", "table": "t", "root": "run_folder"}
    run_id = body["output_location"]["run_id"]
    (found,) = (where / "out").glob(f"*/{run_id}")
    _held(found)


# -- 4: a published report is recorded apart from the target receipts ------------------------


def test_a_report_under_an_allocated_run_folder_is_found_with_no_target_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import _layout, _pointer

    root = _project(tmp_path / "proj")
    cfg = write_pipeline(root, notes=True, relative=True, name="case.yaml")
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    data["name"] = "pipe"
    cfg.write_text(yaml.dump(data), encoding="utf-8")
    clash = "20000101T000000000000Z-00000000"
    (root / "out" / "pipe" / clash).mkdir(parents=True)
    real = _layout.new_run_id
    monkeypatch.setattr(
        _layout, "new_run_id", lambda s, i, extra=0: clash if extra == 0 else real(s, i, extra)
    )
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    monkeypatch.chdir(root)
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        result = runner.invoke(app, ["run", cfg.name, "--json"])
    assert result.exit_code == 4, result.output
    post = json.loads(result.stdout)["post_scan"]
    where = post["report_location"]
    assert post["report"] is None
    assert where["run_id"] != clash  # the folder named `clash` was taken, so the id has a suffix
    assert where == {
        "kind": "default_report",
        "table": "customers",
        "root": "run_folder",
        "run_id": where["run_id"],
        "project": "cwd_marker",
        "pipeline": "declared",
    }
    report = root / "out" / "pipe" / where["run_id"] / "masked" / "case.post-scan.json"
    assert json.loads(report.read_text(encoding="utf-8"))["config_sha256"] == sha256(
        cfg.read_bytes()
    )


def test_a_report_written_before_a_failed_evidence_write_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import _pointer

    root = _project(tmp_path / "proj")
    cfg = write_pipeline(root, post={"integrity": True}, relative=True, name="case.yaml")
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    data["name"] = "pipe"
    cfg.write_text(yaml.dump(data), encoding="utf-8")
    in_the_way = root / f"{MARKER}_evidence"
    in_the_way.mkdir()
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["run", cfg.name, "--json", "--evidence-out", in_the_way.name])
    assert result.exit_code == 3, result.output
    post = json.loads(result.stdout)["post_scan"]
    where = post["report_location"]
    assert post["report"] is None and where["kind"] == "default_report"
    report = root / "out" / "pipe" / where["run_id"] / "masked" / "case.post-scan.json"
    assert json.loads(report.read_text(encoding="utf-8"))["config_sha256"] == sha256(
        cfg.read_bytes()
    )
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()


# -- 5: origin tags --------------------------------------------------------------------------


def test_a_bare_link_into_another_folder_is_walked_from_that_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = _project(tmp_path / "other")
    (other / ".git").mkdir()
    real = _write(other / "real.yaml", _config(other, name="pipe"))
    here = tmp_path / "here"
    here.mkdir()
    (here / "link.yaml").symlink_to(real)
    _, body = _run(monkeypatch, ["link.yaml"], here)
    where = body["output_location"]
    assert where["project"] == "config_dir_marker", where
    _held(other / "out" / "pipe" / where["run_id"])


def test_the_only_member_picked_without_a_name_is_carried_in_the_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path / "proj")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    _, body = _run(monkeypatch, [], root)
    where = body["output_location"]
    assert (where["project"], where["pipeline"], where["member"]) == (
        "cwd_marker",
        "member_only",
        "orders",
    )
    _held(root / "out" / "orders" / where["run_id"])
