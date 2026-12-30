"""A file target that is the same file as a file source of the run is refused.

`validate`, `validate preflight`, `run` and `decoy.mask()` refuse with
`layout.output_path_is_source` before a source is read or anything is written. "Same file" is
the destination key of the two-outputs rule: spelling, `..`, symlinks, hard links and case
folding where the disk folds.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK
from decoy.cli.io import LayoutError
from tests.csv_sources import csv_source
from tests.e2e.project_layout.test_layout_gate import install_read_spy

runner = CliRunner()
CODE = "layout.output_path_is_source"
SOURCE_BYTES = b"email\na@example.com\nb@example.com\n"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need POSIX here")


@pytest.fixture
def read_spy(monkeypatch) -> list[str]:
    return install_read_spy(monkeypatch)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    for name in ("a", "b"):
        (root / "data" / f"{name}.csv").write_bytes(SOURCE_BYTES)
    return root


def _cfg(root: Path, targets: dict[str, str], **extra: object) -> dict:
    cfg: dict = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {n: csv_source(root / "data" / f"{n}.csv") for n in targets},
        "tables": [
            {"name": n, "columns": [{"name": "email", "strategy": "redact"}]} for n in targets
        ],
        "targets": {n: {"type": "file", "format": "csv", "path": p} for n, p in targets.items()},
    }
    cfg.update(extra)
    return cfg


def _write(root: Path, cfg: dict, rel: str = "pipeline.yaml") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _spelling(root: Path, kind: str) -> str:
    """Another name for `data/a.csv`."""
    source = root / "data" / "a.csv"
    if kind == "same":
        return str(source)
    if kind == "dotdot":
        (root / "data" / "sub").mkdir()
        return str(root / "data" / "sub" / ".." / "a.csv")
    if kind == "symlink":
        (root / "link.csv").symlink_to(source)
        return str(root / "link.csv")
    if kind == "folder-symlink":
        (root / "alias").symlink_to(root / "data", target_is_directory=True)
        return str(root / "alias" / "a.csv")
    assert kind == "hardlink"
    os.link(source, root / "hard.csv")
    return str(root / "hard.csv")


ROUTES = {
    "validate": ["validate"],
    "preflight": ["validate", "preflight"],
    "run": ["run"],
    "chunked": ["run", "--chunked"],
}


def _refused(result, *parts: str) -> None:
    assert result.exit_code == EXIT_INPUT, result.output
    flat = "".join(result.output.split())
    assert CODE in flat, result.output
    for part in parts:
        assert part in flat
    assert "example.com" not in result.output


@posix_only
@pytest.mark.usefixtures("mask_secret")
@pytest.mark.parametrize("kind", ["same", "dotdot", "symlink", "folder-symlink", "hardlink"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_target_on_its_own_source_is_refused(
    root: Path, read_spy: list[str], route: str, kind: str
) -> None:
    cfg = _write(root, _cfg(root, {"a": _spelling(root, kind)}))
    before = _tree(root)
    result = runner.invoke(app, [*ROUTES[route], str(cfg), "--json"])
    _refused(result, "targets.a.path", "sources.a.path")
    assert read_spy == []
    assert _tree(root) == before


@pytest.mark.usefixtures("mask_secret")
@pytest.mark.parametrize("route", ROUTES)
def test_a_target_on_another_tables_source_is_refused(
    root: Path, read_spy: list[str], route: str
) -> None:
    targets = {"a": str(root / "data" / "b.csv"), "b": str(root / "data" / "new.csv")}
    cfg = _write(root, _cfg(root, targets))
    before = _tree(root)
    _refused(
        runner.invoke(app, [*ROUTES[route], str(cfg), "--json"]), "targets.a.path", "sources.b.path"
    )
    assert read_spy == []
    assert _tree(root) == before


@pytest.mark.usefixtures("mask_secret")
def test_a_quarantine_file_on_a_source_is_refused(root: Path, read_spy: list[str]) -> None:
    quarantine = {"enabled": True, "output_path": str(root / "data" / "a.csv")}
    cfg = _write(root, _cfg(root, {"a": str(root / "data" / "masked.csv")}, quarantine=quarantine))
    before = _tree(root)
    _refused(
        runner.invoke(app, ["run", str(cfg), "--json"]), "quarantine.output_path", "sources.a.path"
    )
    assert read_spy == []
    assert _tree(root) == before


@pytest.mark.usefixtures("mask_secret")
def test_out_dir_that_places_a_target_on_a_source_is_refused(
    root: Path, read_spy: list[str]
) -> None:
    cfg = _write(root, _cfg(root, {"a": "a.csv"}))
    before = _tree(root)
    result = runner.invoke(app, ["run", str(cfg), "--out-dir", str(root / "data"), "--json"])
    _refused(result, "targets.a.path", "sources.a.path")
    assert read_spy == []
    assert _tree(root) == before


@pytest.mark.usefixtures("mask_secret")
def test_a_refused_run_writes_its_result_file(root: Path, tmp_path: Path) -> None:
    cfg = _write(root, _cfg(root, {"a": str(root / "data" / "a.csv")}))
    result_file = tmp_path / "result.json"
    before = (root / "data" / "a.csv").read_bytes()
    _refused(runner.invoke(app, ["run", str(cfg), "--result", str(result_file), "--json"]))
    assert result_file.is_file()
    assert (root / "data" / "a.csv").read_bytes() == before


@pytest.mark.usefixtures("mask_secret")
def test_run_all_refuses_the_pipeline_that_writes_its_source(root: Path) -> None:
    _write(root, _cfg(root, {"a": str(root / "data" / "a.csv")}), "pipelines/bad/pipeline.yaml")
    before = (root / "data" / "a.csv").read_bytes()
    result = runner.invoke(app, ["--project", str(root), "run", "--all", "--json"])
    assert result.exit_code != EXIT_OK, result.output
    assert CODE in result.output
    assert (root / "data" / "a.csv").read_bytes() == before


@pytest.mark.usefixtures("mask_secret")
def test_a_target_on_a_duckdb_source_database_is_refused(root: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    db = root / "data" / "in.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE t AS SELECT 'a@example.com' AS email")
    con.close()
    cfg = _write(root, _cfg(root, {"t": str(db)}))
    (root / "data" / "t.csv").write_bytes(SOURCE_BYTES)
    before = db.read_bytes()
    result = runner.invoke(app, ["run", str(cfg), "--duckdb-source", f"t={db}", "--json"])
    _refused(result, "targets.t.path", "--duckdb-source")
    assert db.read_bytes() == before


@pytest.mark.usefixtures("mask_secret")
def test_a_relative_target_in_a_new_run_folder_is_not_a_collision(root: Path) -> None:
    cfg = _write(root, _cfg(root, {"a": "a.csv"}), "data/pipeline.yaml")
    for args in (["validate"], ["validate", "preflight"], ["run"]):
        result = runner.invoke(app, [*args, str(cfg), "--json"])
        assert result.exit_code == EXIT_OK, result.output
    assert (root / "data" / "a.csv").read_bytes() == SOURCE_BYTES


@pytest.mark.usefixtures("mask_secret")
@pytest.mark.parametrize("args", [["validate"], ["validate", "preflight"], ["run"]])
def test_an_existing_target_that_is_no_source_keeps_its_warning(
    root: Path, args: list[str]
) -> None:
    (root / "old.csv").write_bytes(SOURCE_BYTES)
    cfg = _write(root, _cfg(root, {"a": str(root / "old.csv")}))
    result = runner.invoke(app, [*args, str(cfg), "--json"])
    assert result.exit_code == EXIT_OK, result.output
    if args != ["run"]:
        assert "would_overwrite" in result.output


def _mask_refused(*locations: str, **kwargs: object) -> None:
    with pytest.raises(LayoutError) as exc:
        decoy.mask(**kwargs)
    assert exc.value.code == CODE
    for location in locations:
        assert location in str(exc.value)
    assert "example.com" not in str(exc.value)


@pytest.fixture
def no_api_read(monkeypatch) -> None:
    def _no_read(*_args, **_kwargs):
        raise AssertionError("a source was read before the refusal")

    monkeypatch.setattr("decoy.api._load_sources_from_config", _no_read)
    monkeypatch.setattr("decoy.api.check_before_read", _no_read)
    monkeypatch.setattr("decoy_engine.run_pipeline", _no_read)


@pytest.mark.usefixtures("mask_secret", "no_api_read")
def test_mask_refuses_a_declared_target_on_a_source(root: Path) -> None:
    cfg = _cfg(root, {"a": str(root / "data" / "a.csv")})
    before = _tree(root)
    _mask_refused("targets.a.path", "sources.a.path", config=cfg)
    _mask_refused("targets.a.path", "sources.a.path", config=_write(root, cfg))
    assert {k: v for k, v in _tree(root).items() if k != "pipeline.yaml"} == before


@pytest.mark.usefixtures("mask_secret", "no_api_read")
def test_mask_refuses_an_out_override_on_a_source(root: Path) -> None:
    cfg = _write(root, _cfg(root, {"a": "masked.csv"}))
    _mask_refused("targets.a.path", "sources.a.path", config=cfg, out=str(root / "data" / "a.csv"))
    assert (root / "data" / "a.csv").read_bytes() == SOURCE_BYTES


@pytest.mark.usefixtures("mask_secret", "no_api_read")
def test_mask_refuses_an_out_that_is_the_data_path(root: Path) -> None:
    path = root / "data" / "b.csv"
    cfg = _write(root, _cfg(root, {"a": "masked.csv"}))
    _mask_refused("targets.a.path", "sources.a.path", data=str(path), config=cfg, out=str(path))
    assert path.read_bytes() == SOURCE_BYTES


@pytest.mark.usefixtures("mask_secret")
def test_mask_data_in_memory_replaces_the_declared_source(root: Path) -> None:
    import pandas as pd

    path = root / "data" / "a.csv"
    cfg = _write(root, _cfg(root, {"a": str(path)}))
    decoy.mask(pd.DataFrame({"email": ["a@example.com"]}), cfg)
    assert path.read_bytes() != SOURCE_BYTES
