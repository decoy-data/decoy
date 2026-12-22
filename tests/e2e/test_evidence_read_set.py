"""F3: a run writes `cli-evidence/v1`; every reader still reads `cli-local-1` and refuses any other tag.

The committed fixture `tests/fixtures/evidence/cli-local-1/cli_local_1_manifest.json` is a manifest written
before the rename. Its three files are recreated byte for byte under the test's working folder
(paths in the manifest are relative to it), so fingerprint verification runs for real.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import (
    ManifestError,
    build_manifest,
    check_manifest,
    compute_manifest_hash,
)
from decoy.cli.library import store_evidence
from tests.csv_sources import csv_source

runner = CliRunner()

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "evidence" / "cli-local-1"
PIPELINE = b"version: 2\nsources:\n  customers:\n    type: file\n    path: in.csv\n"
INPUT = b"email\nfoo@bar.com\nbaz@qux.com\n"
OUTPUT = b"email\nA@B.com\nC@D.com\n"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The fixture manifest's files, recreated; the working folder is where its paths start."""
    (tmp_path / "pipeline.yaml").write_bytes(PIPELINE)
    (tmp_path / "in.csv").write_bytes(INPUT)
    (tmp_path / "out.csv").write_bytes(OUTPUT)
    (tmp_path / "old.json").write_bytes((FIXTURE / "cli_local_1_manifest.json").read_bytes())
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _current_manifest(tmp_path: Path) -> dict[str, Any]:
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    pipeline = tmp_path / "pipeline.yaml"
    config = {
        "version": 2,
        "sources": {"customers": csv_source(src)},
        "tables": [{"name": "customers", "columns": []}],
        "targets": {"customers": {"type": "file", "format": "csv", "path": str(out)}},
    }
    return build_manifest(
        pipeline_path=pipeline,
        config_dict=config,
        run_result={"row_counts": {"customers": 2}},
        cli_version="0.0.0",
        engine_version="0.28.16",
    )


def test_f3a_a_run_writes_the_new_tag_and_the_engine_stores_it(project: Path) -> None:
    manifest = _current_manifest(project)
    from decoy_engine.records import kind_spec

    spec = kind_spec("evidence")
    assert manifest["schema_version"] == spec.payload_schema == "cli-evidence/v1"
    assert spec.accepts_tag("cli-local-1") and not spec.accepts_tag("cli-local-2")
    outcome = store_evidence(
        manifest,
        root=project / ".decoy",
        label="pipeline.yaml",
        invocation_id="00000000-0000-4000-8000-0000000000a1",
    )
    assert outcome.status == "stored", outcome.code


def test_f3d_show_and_verify_read_the_old_tag(project: Path) -> None:
    for verb in ("show", "verify"):
        result = runner.invoke(app, ["report", verb, "old.json"])
        assert result.exit_code == 0, f"{verb}: {result.output}"


def test_f3d_diff_reads_an_old_and_a_new_manifest(project: Path) -> None:
    new = _current_manifest(project)
    (project / "new.json").write_text(json.dumps(new), encoding="utf-8")
    result = runner.invoke(app, ["report", "diff", "old.json", "new.json"])
    assert result.exit_code == 0, result.output


def test_f3d_the_fixture_is_a_real_old_manifest() -> None:
    manifest = json.loads((FIXTURE / "cli_local_1_manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "cli-local-1"
    assert manifest["manifest_hash"] == compute_manifest_hash(manifest)


def test_f3e_an_unknown_tag_is_refused_as_malformed() -> None:
    manifest = json.loads((FIXTURE / "cli_local_1_manifest.json").read_text(encoding="utf-8"))
    bad = copy.deepcopy(manifest)
    bad["schema_version"] = "cli-local-2"
    with pytest.raises(ManifestError) as caught:
        check_manifest(bad)
    assert caught.value.kind == "malformed"
    message = caught.value.message
    assert "schema_version" in message
    assert "cli-evidence/v1" in message and "cli-local-1" in message
