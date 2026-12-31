"""`decoy run --duckdb-source TABLE=DB_PATH` reads an input table from a DuckDB
database file.

Covers the DuckDB-in CLI slice (docs/plans/2026-10-24-cli-duckdb-in-source.md):
the relation is acquired read-only to a temporary Parquet, the in-memory source
is rewritten to that Parquet before engine validation, and the normal parquet
masking path (default + --chunked + native eligibility) runs over it unchanged.
The engine's source schema is never touched; the DuckDB-ness is a CLI-side
snapshot, mirroring the engine's postgres_snapshot DB-input pattern.
"""

from __future__ import annotations

import json as _json
import os
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from decoy.cli.run import _prepare
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

# Keyed strategies need an admitted mask secret (engine 0.17.0); see tests/keyed_secret.py.
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

_COLUMNS = [
    {"name": "id", "strategy": "passthrough"},
    {"name": "name", "strategy": "hash", "namespace": "name_ns"},
    {"name": "age", "strategy": "passthrough"},
]
_PEOPLE = [("A00001", "Alice", 31), ("A00002", "Bob", 4), ("A00003", "Carol", 57)]


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [p[0] for p in _PEOPLE],
            "name": [p[1] for p in _PEOPLE],
            "age": [p[2] for p in _PEOPLE],
        }
    )


def _make_duckdb(path: Path, table: str = "people", frame: pd.DataFrame | None = None) -> Path:
    import duckdb

    con = duckdb.connect(str(path))
    try:
        con.register("df", _frame() if frame is None else frame)
        # Quote the table identifier so a reserved word (e.g. "order") is a valid name.
        con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM df')
    finally:
        con.close()
    return path


def _config(tmp_path: Path, sources: dict[str, Any], *, out: str = "out.csv") -> Path:
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": sources,
        "tables": [{"name": "people", "columns": _COLUMNS}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / out)}},
    }
    import yaml

    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# Parity: a DuckDB source masks exactly as the same data from a Parquet source
# --------------------------------------------------------------------------


def test_duckdb_source_matches_parquet_source(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})  # no YAML source; the flag supplies it
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    assert result.exit_code == 0, result.output
    got = pd.read_csv(tmp_path / "out.csv", dtype=str)

    # Reference: identical rows from a plain Parquet source.
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    _frame().to_parquet(ref_dir / "in.parquet", index=False)
    ref_config = _config(
        ref_dir,
        {"people": {"type": "file", "format": "parquet", "path": str(ref_dir / "in.parquet")}},
    )
    assert runner.invoke(app, ["run", str(ref_config)]).exit_code == 0
    expected = pd.read_csv(ref_dir / "out.csv", dtype=str)

    pd.testing.assert_frame_equal(got, expected, check_dtype=False)
    # Masking actually happened: id/age passthrough, name hashed.
    assert got["id"].tolist() == ["A00001", "A00002", "A00003"]
    assert got["age"].tolist() == ["31", "4", "57"]
    assert got["name"].tolist() != ["Alice", "Bob", "Carol"]


def test_duckdb_source_json_record_ok(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    result = runner.invoke(app, ["run", str(config), "--json", "--duckdb-source", f"people={db}"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert payload["command"] == "run"
    assert payload["status"] == "ok"


def test_duckdb_source_chunked(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    result = runner.invoke(
        app, ["run", str(config), "--chunked", "--duckdb-source", f"people={db}"]
    )
    assert result.exit_code == 0, result.output
    got = pd.read_csv(tmp_path / "out.csv", dtype=str)
    assert got["id"].tolist() == ["A00001", "A00002", "A00003"]


def test_duckdb_source_overrides_declared_yaml_source(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    # The YAML declares a source that does not exist; the flag must override it.
    config = _config(
        tmp_path,
        {"people": csv_source(tmp_path / "nope.csv")},
    )
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out.csv").exists()


# --------------------------------------------------------------------------
# Read-only + temp cleanup
# --------------------------------------------------------------------------


def test_source_database_is_not_modified(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    before = db.read_bytes()
    config = _config(tmp_path, {})
    assert (
        runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"]).exit_code == 0
    )
    assert db.read_bytes() == before


def test_temp_parquet_is_cleaned_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    created: list[Path] = []
    real_acquire = _prepare.acquire_relation

    def spying_acquire(db_path, relation, dest_dir):
        created.append(dest_dir)
        return real_acquire(db_path, relation, dest_dir)

    monkeypatch.setattr(_prepare, "acquire_relation", spying_acquire)
    assert (
        runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"]).exit_code == 0
    )
    assert created, "the run did not create a temp dir for the duckdb snapshot"
    assert all(not d.exists() for d in created)


def _two_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, beside: pd.DataFrame | None = None
) -> Path:
    """A current folder and a pipeline folder; `beside` is the frame of a database of the same
    name in the pipeline folder, which no part of a run may look at."""
    project = tmp_path / "pipeline-folder"
    project.mkdir()
    if beside is not None:
        _make_duckdb(project / "in.duckdb", frame=beside)
    monkeypatch.chdir(tmp_path)
    return _config(project, {})


@pytest.mark.parametrize(
    "beside",
    [
        pytest.param(None, id="only-in-the-current-folder"),
        pytest.param(_frame().assign(id=["X1", "X2", "X3"]), id="same-schema-beside"),
        pytest.param(_frame().assign(extra=["e", "e", "e"]), id="other-schema-beside"),
    ],
)
def test_a_relative_database_path_is_read_from_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, beside: pd.DataFrame | None
):
    _make_duckdb(tmp_path / "in.duckdb")
    config = _two_folders(tmp_path, monkeypatch, beside)

    result = runner.invoke(app, ["run", str(config), "--duckdb-source", "people=in.duckdb"])

    assert result.exit_code == 0, result.output
    assert list(pd.read_csv(config.parent / "out.csv")["id"]) == [p[0] for p in _PEOPLE]


def test_the_columns_checked_are_those_of_the_database_that_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """An undeclared column in the current folder's database refuses, although the database of
    the same name beside the pipeline has only declared ones."""
    _make_duckdb(tmp_path / "in.duckdb", frame=_frame().assign(extra=["e", "e", "e"]))
    config = _two_folders(tmp_path, monkeypatch, _frame())

    result = runner.invoke(app, ["run", str(config), "--duckdb-source", "people=in.duckdb"])

    assert result.exit_code == EXIT_INPUT, result.output
    assert not (config.parent / "out.csv").exists()


def test_a_folder_change_between_the_check_and_the_read_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _make_duckdb(tmp_path / "in.duckdb")
    config = _two_folders(tmp_path, monkeypatch)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _make_duckdb(elsewhere / "in.duckdb", frame=_frame().assign(id=["X1", "X2", "X3"]))
    real_check = _prepare.check_declared_before_acquire

    def check_then_move(*args):
        real_check(*args)
        os.chdir(elsewhere)

    monkeypatch.setattr(_prepare, "check_declared_before_acquire", check_then_move)

    result = runner.invoke(app, ["run", str(config), "--duckdb-source", "people=in.duckdb"])

    assert result.exit_code == 0, result.output
    assert list(pd.read_csv(config.parent / "out.csv")["id"]) == [p[0] for p in _PEOPLE]


def test_a_table_named_twice_takes_the_last_database(tmp_path: Path):
    first = _make_duckdb(tmp_path / "first.duckdb", frame=_frame().assign(id=["X1", "X2", "X3"]))
    last = _make_duckdb(tmp_path / "last.duckdb")
    config = _config(tmp_path, {})
    flags = ["--duckdb-source", f"people={first}", "--duckdb-source", f"people={last}"]

    result = runner.invoke(app, ["run", str(config), *flags])

    assert result.exit_code == 0, result.output
    assert list(pd.read_csv(tmp_path / "out.csv")["id"]) == [p[0] for p in _PEOPLE]


@pytest.mark.parametrize("which", [0, 1], ids=["first", "last"])
def test_every_database_named_is_protected_from_the_outputs(tmp_path: Path, which: int):
    named = [_make_duckdb(tmp_path / f"{i}.duckdb") for i in (0, 1)]
    config = _config(tmp_path, {}, out=f"{which}.duckdb")
    before = named[which].read_bytes()
    flags = [part for db in named for part in ("--duckdb-source", f"people={db}")]

    result = runner.invoke(app, ["run", str(config), *flags])

    assert result.exit_code == EXIT_INPUT, result.output
    assert named[which].read_bytes() == before


# --------------------------------------------------------------------------
# Usage errors -> EXIT_INPUT, never a traceback
# --------------------------------------------------------------------------


def test_missing_database_file_is_usage_error(tmp_path: Path):
    config = _config(tmp_path, {})
    result = runner.invoke(
        app, ["run", str(config), "--duckdb-source", f"people={tmp_path / 'absent.duckdb'}"]
    )
    assert result.exit_code == EXIT_INPUT
    assert "not found" in result.output
    assert "Traceback" not in result.output
    assert not (tmp_path / "out.csv").exists()


def test_unknown_relation_is_usage_error(tmp_path: Path):
    config = _config(tmp_path, {})
    # The DB holds a `customers` relation, not the `people` the flag asks for,
    # so the catalog lookup misses and the run refuses before masking.
    db = _make_duckdb(tmp_path / "other.duckdb", table="customers")
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    assert result.exit_code == EXIT_INPUT
    assert "the relation was not found in the database" in result.output
    assert "people" not in result.output
    assert not (tmp_path / "out.csv").exists()


def test_table_not_in_pipeline_is_usage_error(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"ghost={db}"])
    assert result.exit_code == EXIT_INPUT
    assert "names a table that is not in the pipeline `tables:`" in result.output
    assert "ghost" not in result.output
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize("bad", ["peoplenoeq", "1people=x.duckdb", "=x.duckdb", "people="])
def test_malformed_flag_is_usage_error(tmp_path: Path, bad: str):
    config = _config(tmp_path, {})
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", bad])
    assert result.exit_code == EXIT_INPUT
    assert not (tmp_path / "out.csv").exists()


def test_evidence_out_combo_is_refused(tmp_path: Path):
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    result = runner.invoke(
        app,
        [
            "run",
            str(config),
            "--duckdb-source",
            f"people={db}",
            "--evidence-out",
            str(tmp_path / "ev.json"),
        ],
    )
    assert result.exit_code == EXIT_USAGE
    assert "evidence-out" in result.output
    assert not (tmp_path / "ev.json").exists()
    assert not (tmp_path / "out.csv").exists()


# --------------------------------------------------------------------------
# Native eligibility: the rewritten source is an ordinary parquet source
# --------------------------------------------------------------------------


def _broken_status():
    from decoy_engine import NativeCompanionStatus

    return NativeCompanionStatus(
        present=True,
        ok=False,
        abi_expected="1",
        abi_actual="1",
        version="9.9.9",
        reason="kat-corrupt",
        cause=RuntimeError("x"),
    )


def test_duckdb_source_runs_on_python_with_broken_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # A default run does not refuse a broken companion; it runs on Python.
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    monkeypatch.setattr("decoy_engine.native_companion_status", _broken_status)
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out.csv").exists()


def test_duckdb_source_two_tables(tmp_path: Path):
    """The flag is repeatable and each flag feeds its OWN table. The two sources
    carry DISTINCT rows, so a source mix-up (both tables reading one DB) would be
    caught: each output's passthrough `age` must match ITS source's ages."""
    import yaml

    staff = pd.DataFrame({"id": [10, 20, 30], "name": ["Dan", "Eve", "Fay"], "age": [20, 40, 60]})
    db1 = _make_duckdb(tmp_path / "a.duckdb", table="people")  # ages 31, 4, 57
    db2 = _make_duckdb(tmp_path / "b.duckdb", table="staff", frame=staff)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {},
        "tables": [
            {"name": "people", "columns": _COLUMNS},
            {"name": "staff", "columns": _COLUMNS},
        ],
        "targets": {
            "people": {"type": "file", "format": "csv", "path": str(tmp_path / "people_out.csv")},
            "staff": {"type": "file", "format": "csv", "path": str(tmp_path / "staff_out.csv")},
        },
    }
    config = tmp_path / "pipeline.yaml"
    config.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(
        app,
        ["run", str(config), "--duckdb-source", f"people={db1}", "--duckdb-source", f"staff={db2}"],
    )
    assert result.exit_code == 0, result.output
    people_out = pd.read_csv(tmp_path / "people_out.csv", dtype=str)
    staff_out = pd.read_csv(tmp_path / "staff_out.csv", dtype=str)
    # Passthrough age pins each output to its own source (a mix-up would fail here).
    assert people_out["age"].tolist() == ["31", "4", "57"]
    assert staff_out["age"].tolist() == ["20", "40", "60"]
    # Both masked (name != plaintext), and distinct sources give distinct masked names.
    assert people_out["name"].tolist() != ["Alice", "Bob", "Carol"]
    assert staff_out["name"].tolist() != ["Dan", "Eve", "Fay"]
    assert people_out["name"].tolist() != staff_out["name"].tolist()


def test_duckdb_source_reserved_word_table_name(tmp_path: Path):
    """A table whose name is a SQL reserved word (``order``) reads correctly: the
    COPY quotes the catalog's exact name, so it is not a parser error."""
    import yaml

    db = _make_duckdb(tmp_path / "in.duckdb", table="order")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {},
        "tables": [{"name": "order", "columns": _COLUMNS}],
        "targets": {"order": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    config = tmp_path / "pipeline.yaml"
    config.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"order={db}"])
    assert result.exit_code == 0, result.output
    got = pd.read_csv(tmp_path / "out.csv", dtype=str)
    assert got["name"].tolist() != ["Alice", "Bob", "Carol"]  # masked, read via quoted identifier


def test_duckdb_source_malformed_tables_does_not_crash(tmp_path: Path):
    """A malformed `tables:` (not a list) must not crash the flag path with a
    TypeError. With the flag present it fails the same way as without it (schema
    validation), not a flag-specific usage error or a traceback."""
    import yaml

    db = _make_duckdb(tmp_path / "in.duckdb")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {},
        "tables": 3,  # malformed on purpose
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    config = tmp_path / "p.yaml"
    config.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with_flag = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    without = runner.invoke(app, ["run", str(config)])
    assert with_flag.exit_code == without.exit_code  # the flag does not change the failure mode
    assert with_flag.exit_code != 0
    assert "Traceback" not in with_flag.output


def test_a_database_path_that_cannot_be_resolved_is_refused_by_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A symlink loop. The run refuses it, so `--json` and `--result` carry the refusal, and the
    other databases stay protected."""
    monkeypatch.chdir(tmp_path)
    good = _make_duckdb(tmp_path / "good.duckdb")
    before = good.read_bytes()
    (tmp_path / "a.duckdb").symlink_to(tmp_path / "b.duckdb")
    (tmp_path / "b.duckdb").symlink_to(tmp_path / "a.duckdb")
    config = str(_config(tmp_path, {}))
    loop = ["run", config, "--duckdb-source", "people=a.duckdb", "--json"]

    said = runner.invoke(app, [*loop, "--result", "r.json"])
    onto = runner.invoke(
        app, [*loop, "--duckdb-source", "people=good.duckdb", "--result", "good.duckdb"]
    )

    assert said.exit_code == EXIT_INPUT, said.output
    assert "--duckdb-source" in _json.loads(said.stdout)["error"]
    assert _json.loads((tmp_path / "r.json").read_text())["exit_code"] == EXIT_INPUT
    assert onto.exit_code != 0
    assert good.read_bytes() == before


@pytest.mark.parametrize("parent", ["loop", "nowhere"])
def test_a_path_through_a_broken_link_never_ends_at_a_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parent: str
):
    """`loop/../in.duckdb` cannot be opened, so the database beside the link is not taken."""
    monkeypatch.chdir(tmp_path)
    _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    (tmp_path / "loop").symlink_to(tmp_path / "loop")

    result = runner.invoke(
        app, ["run", str(config), "--duckdb-source", f"people={parent}/../in.duckdb", "--json"]
    )

    assert result.exit_code == EXIT_INPUT, result.output
    assert "--duckdb-source" in _json.loads(result.stdout)["error"]
    assert not (tmp_path / "out.csv").exists()


def _failing_copy(monkeypatch: pytest.MonkeyPatch, message: str) -> None:
    """DuckDB fails to write the copy of the relation, with `message`."""
    import duckdb

    real = duckdb.connect

    class Failing:
        def __init__(self, conn: Any) -> None:
            self._conn = conn

        def execute(self, sql: str, *args: Any) -> Any:
            if sql.startswith("COPY"):
                raise duckdb.IOException(message)
            return self._conn.execute(sql, *args)

        def close(self) -> None:
            self._conn.close()

    monkeypatch.setattr(duckdb, "connect", lambda *a, **k: Failing(real(*a, **k)))


@pytest.mark.parametrize(
    ("message", "temp_is_full"),
    [
        ('IO Error: Could not write file "x": No space left on device', True),
        ('IO Error: Could not read from file "x"', False),
    ],
    ids=["full", "other"],
)
def test_a_full_temp_folder_is_named_as_the_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, message: str, temp_is_full: bool
) -> None:
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _config(tmp_path, {})
    _failing_copy(monkeypatch, message)
    result = runner.invoke(app, ["run", str(config), "--duckdb-source", f"people={db}"])
    assert result.exit_code == 1, result.output
    said = " ".join(result.output.split())
    assert ("the temporary folder is full" in said) is temp_is_full
    assert ("failed reading the relation" in said) is not temp_is_full
    assert str(db) not in said and "No space left" not in said
