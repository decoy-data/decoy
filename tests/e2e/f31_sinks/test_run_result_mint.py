"""One verified result document reaches the library, the `--result` file and `--json`.

Rules consulted: universal, testing, cross-cutting-concerns.

Parity cases are characterization tests of the destination contract (they pass on the previous
head too); the refusal, build-failure and guard cases fail without the typed mint.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy import operands
from decoy.__main__ import app
from decoy.cli.run import _result
from tests.csv_sources import csv_source

MARKER = "f31marker"
runner = CliRunner()


def _config(tmp_path: Path, name: str | None = None, target: str | None = None) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"code": ["a1", "b2"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {
            "t": {"type": "file", "format": "csv", "path": target or str(tmp_path / "out.csv")},
        },
    }
    path = tmp_path / (name or f"{MARKER}_pipeline.yaml")
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("name", "target", "shown"),
    [(None, None, None), ("rows.csv.yaml", "rows.csv", "rows.csv")],
    ids=["absolute-target", "target-spelled-like-the-config-stem"],
)
def test_after_start_the_library_file_and_json_carry_one_payload(
    tmp_path: Path, name: str | None, target: str | None, shown: str | None
) -> None:
    cfg = _config(tmp_path, name, target)
    out = tmp_path / "res.json"
    # The evidence file spells the target's leaf, so the leaf is also an operand of the run.
    folder = ["--out-dir", str(tmp_path / "outd"), "--evidence-out", str(tmp_path / "rows.csv")]
    folder = folder if target else []
    stored: list[dict] = []

    def keep(payload, **_):
        stored.append(dict(payload))
        return mock.MagicMock(status="stored", result="r1", code=None, evidence=None, root=None)

    with mock.patch("decoy.cli.library.store_run_result", side_effect=keep):
        result = runner.invoke(app, ["run", str(cfg), "--json", "--result", str(out), *folder])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["result_status"] == {"document": "built", "file": "written", "code": None}
    assert len(stored) == 1
    assert stored[0] == body["result"] == json.loads(out.read_text(encoding="utf-8"))
    if shown is not None:
        # A clean success keeps its valid delivery reference, though it spells the config stem.
        assert body["result"]["tables"][0]["delivery"]["output"] == shown


def test_a_refusal_before_the_start_compares_file_and_json_and_stores_nothing(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    out = tmp_path / "res.json"
    with mock.patch("decoy.cli.library.store_run_result") as store:
        result = runner.invoke(
            app,
            ["run", str(cfg), "--json", "--result", str(out), "--notify", "bogus-channel"],
        )
    assert result.exit_code == 1, result.output
    body = json.loads(result.stdout)
    assert body["result"] == json.loads(out.read_text(encoding="utf-8"))
    assert body["result_status"]["file"] == "written"
    store.assert_not_called()


def test_a_refused_result_file_keeps_its_old_contents_and_the_exit(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    target = tmp_path / "out.csv"
    target.write_text("old\n", encoding="utf-8")
    result = runner.invoke(app, ["run", str(cfg), "--json", "--result", str(target)])
    body = json.loads(result.stdout)
    assert result.exit_code != 0, result.output
    assert body["result_status"]["file"] == "failed", body
    assert target.read_text(encoding="utf-8") == "old\n"
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()


def test_a_failed_build_with_a_requested_file_reports_failed_and_keeps_the_exit(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    out = tmp_path / "res.json"
    with mock.patch("decoy_engine.run_result.build_run_result", side_effect=ValueError("bad")):
        result = runner.invoke(app, ["run", str(cfg), "--json", "--result", str(out)])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert "result" not in body
    assert body["result_status"] == {
        "document": "failed",
        "file": "failed",
        "code": "run_result_build_failed",
    }
    assert not out.exists()


def test_the_guard_drops_an_operand_spelled_ref_and_refuses_a_named_restricted_config() -> None:
    payload = {
        "config": {"name": None},
        "tables": [{"delivery": {"output": "x.csv", "reason": {"context": {"storage_ref": "s"}}}}],
        "failure": {"reason": {"context": {"object_ref": MARKER, "storage_ref": "alias"}}},
    }
    with operands.operand_scope():
        operands.record(MARKER, operands.Source.COMMAND_LINE)
        guarded = _result._guarded(payload, restricted=True)
    context = guarded["failure"]["reason"]["context"]
    assert context == {"object_ref": None, "storage_ref": "alias"}
    with pytest.raises(ValueError):
        _result._guarded({"config": {"name": "p.yaml"}, "tables": []}, restricted=True)
    assert _result._guarded({"config": {"name": "p.yaml"}, "tables": []}, restricted=False)
