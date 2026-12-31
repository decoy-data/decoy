"""A name that holds a password or a connection string is refused where it comes in.

Each place a name can come from is tried: a table, a column, a namespace, a header that no
rule names, a Parquet schema and a fixed-width layout. The password is then looked for in
everything the run could have said or written.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
CANARY = "CANARY7Qpw"
NAMES = {
    "url_inside": f"source https://user:{CANARY}@host/x",
    "connection_string": f"prod db postgresql://svc:{CANARY}@db.internal:5432/prod",
}
REASON = "name_holds_password"
# A table name has a rule of its own that refuses `/` and `://` first.
REASONS = {"table": "table_name_refused"}


def _csv(folder: Path, header: str) -> dict:
    path = folder / "in.csv"
    path.write_text(f'"{header}"\nalice\nbob\n', encoding="utf-8")
    return {"type": "file", "format": "csv", "has_header": True, "path": str(path)}


def _config(folder: Path, source: dict, table: str, column: dict) -> Path:
    path = folder / "pipeline.yaml"
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {table: source},
        "tables": [{"name": table, "columns": [column]}],
        "targets": {table: {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _table(folder: Path, name: str) -> Path:
    return _config(folder, _csv(folder, "code"), name, {"name": "code", "strategy": "redact"})


def _column(folder: Path, name: str) -> Path:
    return _config(folder, _csv(folder, name), "t", {"name": name, "strategy": "redact"})


def _namespace(folder: Path, name: str) -> Path:
    column = {"name": "code", "strategy": "hash", "namespace": name}
    return _config(folder, _csv(folder, "code"), "t", column)


def _header(folder: Path, name: str) -> Path:
    path = folder / "in.csv"
    path.write_text(f'code,"{name}"\na,1\nb,2\n', encoding="utf-8")
    source = {"type": "file", "format": "csv", "has_header": True, "path": str(path)}
    return _config(folder, source, "t", {"name": "code", "strategy": "redact"})


def _parquet(folder: Path, name: str) -> Path:
    path = folder / "in.parquet"
    pq.write_table(pa.table({"code": ["a"], name: ["b"]}), path)
    source = {"type": "file", "format": "parquet", "path": str(path)}
    return _config(folder, source, "t", {"name": "code", "strategy": "redact"})


def _layout(folder: Path, name: str) -> Path:
    path = folder / "in.dat"
    path.write_text("a   \nb   \n", encoding="utf-8")
    source = {
        "type": "file",
        "format": "fixed_width",
        "path": str(path),
        "layout": {"columns": [{"name": name, "start": 0, "width": 4}]},
    }
    return _config(folder, source, "t", {"name": name, "strategy": "redact"})


PLACES: dict[str, Callable[[Path, str], Path]] = {
    "table": _table,
    "column": _column,
    "namespace": _namespace,
    "header": _header,
    "parquet_schema": _parquet,
    "layout": _layout,
}


def _made_since(folder: Path, inputs: set[Path]) -> list[Path]:
    return [p for p in folder.rglob("*") if p.is_file() and p not in inputs]


@pytest.mark.parametrize("kind", sorted(NAMES))
@pytest.mark.parametrize("place", sorted(PLACES))
@pytest.mark.parametrize("flags", [("--json",), ()], ids=["json", "human"])
def test_run_refuses_the_name_and_no_output_holds_the_password(
    tmp_path: Path,
    hooks,
    caplog: pytest.LogCaptureFixture,
    place: str,
    kind: str,
    flags: tuple[str, ...],
) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    pipeline = PLACES[place](tmp_path, NAMES[kind])
    inputs = set(_made_since(tmp_path, set()))
    server = hooks()
    caplog.set_level(logging.DEBUG)

    result = runner.invoke(
        app,
        [
            "run",
            str(pipeline),
            "--no-native",
            "--evidence-out",
            str(tmp_path / "evidence.json"),
            "--notify",
            f"webhook:{server.url}",
            "--notify-on",
            "always",
            *flags,
        ],
    )

    assert result.exit_code == 1, result.output
    if "--json" in flags:
        assert REASONS.get(place, REASON) in result.output
    assert CANARY not in result.output
    assert CANARY not in json.dumps(server.bodies)
    assert CANARY not in caplog.text
    made = _made_since(tmp_path, inputs)
    assert not [p.name for p in made if CANARY.encode() in p.read_bytes()]
    assert not [p.name for p in made if p.name in ("out.csv", "evidence.json")]


@pytest.mark.parametrize("kind", sorted(NAMES))
@pytest.mark.parametrize("place", sorted(PLACES))
def test_validate_refuses_the_name(tmp_path: Path, place: str, kind: str) -> None:
    pipeline = PLACES[place](tmp_path, NAMES[kind])
    inputs = set(_made_since(tmp_path, set()))

    result = runner.invoke(app, ["validate", str(pipeline), "--json"])

    assert result.exit_code == 1, result.output
    assert REASONS.get(place, REASON) in result.output
    assert CANARY not in result.output
    assert not [p.name for p in _made_since(tmp_path, inputs) if CANARY.encode() in p.read_bytes()]


@pytest.mark.parametrize(
    "command",
    [
        ["scan", "in.csv", "--has-header", "--json"],
        [
            "init",
            "--preset",
            "minimal",
            "--source",
            "in.csv",
            "--has-header",
            "-o",
            "p.yaml",
            "--yes",
        ],
    ],
    ids=["scan", "init"],
)
def test_reading_a_header_writes_no_password(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    command: list[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "in.csv").write_text(f'code,"{NAMES["url_inside"]}"\na,1\n', encoding="utf-8")
    caplog.set_level(logging.DEBUG)

    result = runner.invoke(app, command)

    assert result.exit_code == 1, result.output
    assert REASON in result.output
    assert CANARY not in result.output
    assert CANARY not in caplog.text
    made = _made_since(tmp_path, {tmp_path / "in.csv"})
    assert not [p.name for p in made if CANARY.encode() in p.read_bytes()]
