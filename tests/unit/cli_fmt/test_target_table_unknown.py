"""PROP-FALLBACK A8a (CLI half): a `targets:` key that names no table is refused early.

The engine schema refuses the key with `config.target_table_unknown`. `decoy run` raises that
refusal before any source read or DuckDB staging, `decoy validate` reports it from the schema,
and `decoy validate compile` refuses before it writes a plan. The finding sits at
`targets.<key>`, not `targets.<key>.format`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.e2e.project_layout.test_layout_gate import (
    _codes,
    _config,
    _project,
    _write,
    install_read_spy,
    runner,
)

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_USAGE

UNKNOWN = "target_table_unknown"


@pytest.fixture
def read_spy(monkeypatch) -> list[str]:
    return install_read_spy(monkeypatch)


def _typo_config(root: Path) -> Path:
    # A source named `custmers` exists, but no table does: a source name alone is not a target.
    cfg = _config(root)
    cfg["sources"]["custmers"] = cfg["sources"]["a"]
    cfg["targets"]["custmers"] = {"type": "file", "format": "csv", "path": "typo.csv"}
    return _write(root, "pipelines/orders/pipeline.yaml", cfg)


def _locations(output: str) -> list[str]:
    import json

    document = json.loads(output)
    entries = document.get("messages", document.get("checks", []))
    return [entry.get("location") for entry in entries if entry.get("code")]


@pytest.mark.parametrize("command", ["run", "validate"])
def test_run_and_validate_refuse_an_unknown_target_key_at_its_own_location(
    tmp_path: Path, read_spy: list[str], command: str
) -> None:
    root = _project(tmp_path)
    result = runner.invoke(app, [command, str(_typo_config(root)), "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert UNKNOWN in _codes(result.output)
    assert "targets.custmers" in _locations(result.output)
    assert "targets.custmers.format" not in _locations(result.output)
    assert read_spy == []
    assert not (root / "out").exists() and not (root / "typo.csv").exists()


def test_unknown_target_key_refuses_before_a_duckdb_relation_is_acquired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.run import _prepare

    seen: list[str] = []

    def spy(*_args, **_kwargs):
        seen.append("acquire_relation")
        raise AssertionError("a DuckDB relation was acquired before the refusal")

    monkeypatch.setattr(_prepare, "acquire_relation", spy)
    root = _project(tmp_path)
    db = str(tmp_path / "missing.duckdb")
    args = ["run", str(_typo_config(root)), "--json", "--duckdb-source", f"a={db}"]
    result = runner.invoke(app, args)
    assert result.exit_code == EXIT_USAGE, result.output
    assert UNKNOWN in _codes(result.output)
    assert seen == []


@pytest.mark.parametrize("json_mode", [False, True])
def test_compile_refuses_an_unknown_target_key_before_writing_its_plan(
    tmp_path: Path, json_mode: bool
) -> None:
    root = _project(tmp_path)
    plan = tmp_path / "plan.yaml"
    args = ["validate", "compile", str(_typo_config(root)), "--output", str(plan)]
    result = runner.invoke(app, [*args, "--json"] if json_mode else args)
    assert result.exit_code == EXIT_USAGE, result.output
    assert UNKNOWN in result.output
    assert "targets.custmers" in result.output
    assert not plan.exists()
