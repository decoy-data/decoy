"""`report integrity --config`: the pipeline's own source, however it is written, is no
mismatch."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A pipeline in a subfolder that names its source relative to itself."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "pipes").mkdir()
    for name in ("data/t.csv", "data/other.csv", "out.csv"):
        (tmp_path / name).write_text("a\nqamark1\n", encoding="utf-8")
    (tmp_path / "out.csv").write_text("a\nREDACTED\n", encoding="utf-8")
    source = {"type": "file", "format": "csv", "has_header": True, "path": "../data/t.csv"}
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": source},
        "tables": [{"name": "t", "columns": [{"name": "a", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    (tmp_path / "pipes" / "p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return tmp_path


def _report(source: str) -> Result:
    argv = ["report", "integrity", "out.csv", "--source", source, "--config", "pipes/p.yaml"]
    return CliRunner().invoke(app, argv)


@pytest.mark.parametrize("form", ["relative", "absolute", "dotted"])
def test_the_declared_source_is_no_mismatch(folder: Path, form: str) -> None:
    given = {
        "relative": "data/t.csv",
        "absolute": str(folder / "data" / "t.csv"),
        "dotted": "pipes/../data/t.csv",
    }[form]
    result = _report(given)
    assert result.exit_code == 0, result.output
    assert "does not match" not in result.stderr


def test_another_file_is_still_a_mismatch(folder: Path) -> None:
    result = _report("data/other.csv")
    assert result.exit_code == 0, result.output
    assert "does not match" in result.stderr


def test_a_hard_link_to_the_declared_source_is_no_mismatch(folder: Path) -> None:
    (folder / "data" / "same.csv").hardlink_to(folder / "data" / "t.csv")
    assert "does not match" not in _report("data/same.csv").stderr


def _declare(folder: Path, table: str, path: str) -> None:
    pipeline = folder / "pipes" / "p.yaml"
    config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    source = {"type": "file", "format": "csv", "has_header": True, "path": path}
    config["sources"][table] = source
    pipeline.write_text(yaml.safe_dump(config), encoding="utf-8")


def test_another_tables_unresolvable_path_changes_nothing(folder: Path) -> None:
    (folder / "data" / "loop").symlink_to(folder / "data" / "loop")
    _declare(folder, "u", "../data/loop")
    result = _report("data/t.csv")
    assert result.exit_code == 0, result.output
    assert "does not match" not in result.stderr


def test_an_unresolvable_declared_path_is_a_warning(folder: Path) -> None:
    (folder / "data" / "loop").symlink_to(folder / "data" / "loop")
    _declare(folder, "t", "../data/loop")
    result = _report("data/t.csv")
    assert result.exit_code == 0, result.output
    assert "does not match" in result.stderr
