"""A declared target whose table the engine did not return is refused (PROP-FALLBACK A8b).

Two-table config, the engine result loses its last table. Every resident route refuses with
`target.table_missing` before any table, quarantine file, vault or token mapping is published.
The wrapper runs the real engine and drops the table afterwards, so the rest of the result is
genuine. Nothing here names a cell value in an expected message; a marker value must stay out
of every output.
"""

from __future__ import annotations

import json
import sqlite3
import stat
from pathlib import Path
from typing import Any, Protocol

import pandas as pd
import pytest
import yaml
from click.testing import Result
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from decoy.cli.io import _pointer

pytestmark = pytest.mark.usefixtures("mask_secret")
runner = CliRunner()


class _Executed(Protocol):
    outputs: dict[str, object]


class _Runner(Protocol):
    def run(self, *args: object, **kwargs: object) -> _Executed: ...


CODE = "target.table_missing"
MARKER = "zz-marker-7c1e"
DROPPED = "tb"


def _config(
    tmp_path: Path,
    a: str,
    b: str,
    *,
    strategy: str = "passthrough",
    vault: bool = False,
    extra: dict | None = None,
) -> dict:
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    for name in ("ta", "tb"):
        pd.DataFrame({"id": [f"{MARKER}-{name}1", f"{MARKER}-{name}2"]}).to_csv(
            src / f"{name}.csv", index=False
        )
    column: dict[str, Any] = {"name": "id", "strategy": strategy}
    if strategy == "tokenize":
        column["namespace"] = "ns"
    if vault:
        column.update({"strategy": "hash", "namespace": "ns", "vault": True})
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {n: csv_source(src / f"{n}.csv") for n in ("ta", "tb")},
        "tables": [{"name": n, "columns": [dict(column)]} for n in ("ta", "tb")],
        "targets": {
            "ta": {"type": "file", "format": "csv", "path": a},
            "tb": {"type": "file", "format": "csv", "path": b},
        },
    }
    config.update(extra or {})
    return config


def _write(tmp_path: Path, config: dict) -> Path:
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


class Probe:
    """What the engine wrapper saw: the path it was given and the final file at that moment."""

    def __init__(self) -> None:
        self.engine_path: str | None = None
        self.final_during: bytes | None = None
        self.emitted: bytes | None = None


def _drop(
    monkeypatch: pytest.MonkeyPatch,
    *,
    drop: bool = True,
    final: Path | None = None,
    rows: int = 0,
) -> Probe:
    """Wrap the real `run_pipeline`: write a quarantine row where it was told to, drop `tb`."""
    import decoy_engine

    real = decoy_engine.run_pipeline
    probe = Probe()

    def wrapped(*args: object, **kwargs: object):
        result = real(*args, **kwargs)
        path = kwargs.get("quarantine_path")
        if path is not None:
            probe.engine_path = path
            if rows:
                probe.emitted = b'{"row": 1}\n' * rows
                Path(path).write_bytes(probe.emitted)
                result.quality_metrics["quarantine"] = {
                    "total_quarantined": rows,
                    "rows_by_table": {"ta": rows},
                    "output_path": path,
                }
            if final is not None:
                probe.final_during = final.read_bytes() if final.exists() else None
        if drop:
            result.outputs.pop(DROPPED, None)
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", wrapped)
    return probe


def _json(text: str) -> dict:
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def _assert_clean(result: Result) -> None:
    assert MARKER not in (result.output or "")
    assert MARKER not in repr(result.exception)


# -- the iterator ------------------------------------------------------------------------


def test_first_next_raises_when_the_last_table_is_missing() -> None:
    import pyarrow as pa

    from decoy.cli.io import TargetTableMissingError, file_targets

    config = {
        "targets": {
            "ta": {"type": "file", "format": "csv", "path": "a.csv"},
            "tb": {"type": "file", "format": "csv", "path": "b.csv"},
        }
    }
    outputs = {"ta": pa.table({"id": ["x"]})}
    with pytest.raises(TargetTableMissingError) as info:
        next(file_targets(config, outputs))
    assert info.value.code == CODE
    assert "tb" in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


# -- decoy run ---------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["fixed", "strict", "direct"])
def test_run_refuses_a_missing_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    a, b = (
        (str(tmp_path / "out" / "a.csv"), str(tmp_path / "out" / "b.csv"))
        if route == "fixed"
        else ("a.csv", "b.csv")
    )
    path = _write(tmp_path, _config(tmp_path, a, b))
    _drop(monkeypatch)
    result = runner.invoke(app, ["run", str(path), "--json"])
    assert result.exit_code == 3, result.output
    envelope = _json(result.stdout)
    assert envelope["code"] == CODE
    assert DROPPED in envelope["error"]
    _assert_clean(result)
    assert not list(tmp_path.rglob("a.csv")) and not list(tmp_path.rglob("b.csv"))


def test_run_text_mode_names_the_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, _config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv")))
    _drop(monkeypatch)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 3
    assert DROPPED in result.output
    _assert_clean(result)
    assert not (tmp_path / "a.csv").exists() and not (tmp_path / "b.csv").exists()


def test_run_with_every_table_exits_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, _config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv")))
    _drop(monkeypatch, drop=False)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "a.csv").exists() and (tmp_path / "b.csv").exists()


def test_chunked_run_with_every_table_exits_zero(tmp_path: Path) -> None:
    path = _write(tmp_path, _config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv")))
    result = runner.invoke(app, ["run", str(path), "--chunked"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "a.csv").exists() and (tmp_path / "b.csv").exists()


# -- AT-A8b-vault ------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["fixed", "direct"])
def test_run_leaves_no_vault_after_a_refusal_and_the_retry_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
        a, b = "a.csv", "b.csv"
    else:
        a, b = str(tmp_path / "out" / "a.csv"), str(tmp_path / "out" / "b.csv")
    path = _write(tmp_path, _config(tmp_path, a, b, vault=True))
    vault = tmp_path / "vault.db"
    args = ["run", str(path), "--vault", str(vault), "--json"]
    with monkeypatch.context() as patch:
        _drop(patch)
        refused = runner.invoke(app, args)
    assert refused.exit_code == 3, refused.output
    assert _json(refused.stdout)["code"] == CODE
    assert not vault.exists()
    assert not list(tmp_path.rglob("a.csv")) and not list(tmp_path.rglob("b.csv"))
    retried = runner.invoke(app, args)
    assert retried.exit_code == 0, retried.output
    assert vault.exists()
    assert list(tmp_path.rglob("a.csv")) and list(tmp_path.rglob("b.csv"))


# -- decoy tokenize ----------------------------------------------------------------------


def _mappings(vault: Path) -> list[tuple]:
    with sqlite3.connect(vault) as db:
        names = [r[0] for r in db.execute("select name from sqlite_master where type='table'")]
        return sorted(row for name in names for row in db.execute(f'select * from "{name}"'))


def test_tokenize_refuses_and_keeps_the_existing_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(
        tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv"), strategy="tokenize"
    )
    path = _write(tmp_path, config)
    vault = tmp_path / "tokens.db"
    first = runner.invoke(app, ["tokenize", str(path), "--vault", str(vault)])
    assert first.exit_code == 0, first.output
    before = _mappings(vault)
    (tmp_path / "a.csv").unlink()
    (tmp_path / "b.csv").unlink()
    for name in ("ta", "tb"):  # new values, so a commit would add mappings
        pd.DataFrame({"id": [f"{MARKER}-new-{name}"]}).to_csv(
            tmp_path / "src" / f"{name}.csv", index=False
        )
    _drop(monkeypatch)
    result = runner.invoke(app, ["tokenize", str(path), "--vault", str(vault), "--json"])
    assert result.exit_code == 3, result.output
    assert CODE in result.output and DROPPED in result.output
    _assert_clean(result)
    assert _mappings(vault) == before
    assert not (tmp_path / "a.csv").exists() and not (tmp_path / "b.csv").exists()


def test_tokenize_with_a_new_vault_leaves_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(
        tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv"), strategy="tokenize"
    )
    path = _write(tmp_path, config)
    vault = tmp_path / "tokens.db"
    _drop(monkeypatch)
    result = runner.invoke(app, ["tokenize", str(path), "--vault", str(vault)])
    assert result.exit_code == 3, result.output
    assert not vault.exists()


# -- decoy.mask --------------------------------------------------------------------------


@pytest.mark.parametrize("route", ["fixed", "direct"])
def test_mask_raises_the_coded_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    from decoy.cli.io import TargetTableMissingError

    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
        a, b = "a.csv", "b.csv"
    else:
        a, b = str(tmp_path / "out" / "a.csv"), str(tmp_path / "out" / "b.csv")
    path = _write(tmp_path, _config(tmp_path, a, b))
    _drop(monkeypatch)
    with pytest.raises(TargetTableMissingError) as info:
        decoy.mask(config=path)
    assert info.value.code == CODE
    assert DROPPED in str(info.value) and MARKER not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert not list(tmp_path.rglob("a.csv")) and not list(tmp_path.rglob("b.csv"))


# -- decoy demo --------------------------------------------------------------------------


def test_demo_refuses_a_missing_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy_engine

    real = decoy_engine.select_execution_adapter

    class _Dropping:
        def __init__(self, inner: _Runner) -> None:
            self._inner = inner

        def run(self, *args: object, **kwargs: object) -> _Executed:
            result = self._inner.run(*args, **kwargs)
            for name in list(result.outputs):
                result.outputs.pop(name)
            return result

    monkeypatch.setattr(decoy_engine, "select_execution_adapter", lambda: _Dropping(real()))
    result = runner.invoke(app, ["demo", "--dir", str(tmp_path / "demo"), "--json"])
    assert result.exit_code == 3, result.output
    envelope = _json(result.stdout)
    assert envelope["code"] == CODE and envelope["error"]
    _assert_clean(result)


# -- AT-A8b-quarantine -------------------------------------------------------------------


def _quarantine_config(tmp_path: Path, a: str, b: str, final: Path) -> dict:
    return _config(
        tmp_path,
        a,
        b,
        extra={"quarantine": {"enabled": True, "output_path": str(final)}},
    )


@pytest.mark.parametrize("seeded", [True, False])
def test_mask_publishes_no_quarantine_before_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seeded: bool
) -> None:
    from decoy.cli.io import TargetTableMissingError

    final = tmp_path / "rows.jsonl"
    if seeded:
        final.write_bytes(b"old bytes\n")
    config = _quarantine_config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv"), final)
    probe = _drop(monkeypatch, final=final, rows=1)
    with pytest.raises(TargetTableMissingError):
        decoy.mask(config=config)
    assert probe.engine_path is not None and Path(probe.engine_path) != final
    assert probe.final_during == (b"old bytes\n" if seeded else None)
    assert (final.read_bytes() if final.exists() else None) == (b"old bytes\n" if seeded else None)
    assert not Path(probe.engine_path).exists()
    assert not (tmp_path / "a.csv").exists()


def test_mask_publishes_the_quarantine_after_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    final = tmp_path / "rows.jsonl"
    final.write_bytes(b"old bytes\n")
    config = _quarantine_config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv"), final)
    probe = _drop(monkeypatch, drop=False, final=final, rows=2)
    decoy.mask(config=config)
    assert probe.final_during == b"old bytes\n"
    assert final.read_bytes() == probe.emitted
    assert stat.S_IMODE(final.stat().st_mode) == 0o600


def test_zero_quarantined_rows_keep_the_seeded_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    final = tmp_path / "rows.jsonl"
    final.write_bytes(b"old bytes\n")
    config = _quarantine_config(tmp_path, str(tmp_path / "a.csv"), str(tmp_path / "b.csv"), final)
    _drop(monkeypatch, drop=False, rows=0)
    decoy.mask(config=config)
    assert final.read_bytes() == b"old bytes\n"


# -- PROP-FALLBACK C-F1b-2: the pass-through placer stages the quarantine ------------------


def _rows_files(tmp_path: Path) -> list[Path]:
    """Every file the quarantine could have left: the final name or any stage of it."""
    return [p for p in tmp_path.rglob("*") if p.is_file() and "rows.jsonl" in p.name]


def _placed_config(tmp_path: Path, route: str, *, strategy: str = "passthrough") -> dict:
    if route == "fixed":
        a, b = str(tmp_path / "out" / "a.csv"), str(tmp_path / "out" / "b.csv")
        rows = str(tmp_path / "out" / "rows.jsonl")
    else:
        a, b, rows = "a.csv", "b.csv", "rows.jsonl"
    return _config(
        tmp_path,
        a,
        b,
        strategy=strategy,
        extra={"quarantine": {"enabled": True, "output_path": rows}},
    )


@pytest.mark.parametrize("route", ["direct", "fixed", "strict"])
def test_run_refusal_leaves_no_quarantine_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, route))
    probe = _drop(monkeypatch, rows=1)
    result = runner.invoke(app, ["run", str(path), "--json"])
    assert result.exit_code == 3, result.output
    assert _json(result.stdout)["code"] == CODE
    assert probe.engine_path is not None
    assert not _rows_files(tmp_path)
    assert not list(tmp_path.rglob("a.csv")) and not list(tmp_path.rglob("b.csv"))


@pytest.mark.parametrize("route", ["direct", "fixed", "strict"])
def test_run_publishes_the_quarantine_bytes_after_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, route))
    probe = _drop(monkeypatch, drop=False, rows=2)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    found = _rows_files(tmp_path)
    assert [p.name for p in found] == ["rows.jsonl"]
    assert found[0].read_bytes() == probe.emitted
    if route == "direct":
        assert probe.engine_path is not None and Path(probe.engine_path) != found[0]


def test_direct_run_with_no_quarantined_rows_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, "direct"))
    _drop(monkeypatch, drop=False, rows=0)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    assert not _rows_files(tmp_path)


def test_direct_run_failing_after_the_check_removes_the_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import _delivery

    monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, "direct"))
    probe = _drop(monkeypatch, drop=False, rows=1)
    monkeypatch.setattr(
        _delivery.DeliverySink,
        "settle_quarantine",
        lambda self, metrics: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code != 0
    assert probe.engine_path is not None
    assert not _rows_files(tmp_path)


@pytest.mark.parametrize("route", ["direct", "fixed"])
def test_tokenize_refusal_leaves_no_quarantine_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    if route == "direct":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, route, strategy="tokenize"))
    vault = tmp_path / "tokens.db"
    _drop(monkeypatch, rows=1)
    result = runner.invoke(app, ["tokenize", str(path), "--vault", str(vault)])
    assert result.exit_code == 3, result.output
    assert not _rows_files(tmp_path)
    assert not list(tmp_path.rglob("a.csv")) and not list(tmp_path.rglob("b.csv"))


def test_direct_publication_works_with_no_advisory_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host with no `fcntl` publishes through the claim file in Decoy's own state."""
    from decoy import _private_file

    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))
    monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, "direct"))
    probe = _drop(monkeypatch, drop=False, rows=2)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    found = _rows_files(tmp_path)
    assert [p.name for p in found] == ["rows.jsonl"]
    assert found[0].read_bytes() == probe.emitted


@pytest.mark.parametrize("command", ["run", "tokenize"])
def test_direct_table_write_failure_after_the_check_leaves_no_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    from decoy.cli.io import _delivery

    monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    strategy = "tokenize" if command == "tokenize" else "passthrough"
    path = _write(tmp_path, _placed_config(tmp_path, "direct", strategy=strategy))
    args = [command, str(path)]
    if command == "tokenize":
        args += ["--vault", str(tmp_path / "tokens.db")]
    _drop(monkeypatch, drop=False, rows=1)

    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError("table write refused")

    # `run` writes through the sink's chunked writer; `tokenize` still writes whole tables.
    hook = (
        (_delivery.DeliverySink, "write_chunked")
        if command == "run"
        else (_delivery, "write_targets")
    )
    fired: list[bool] = []

    def refuse_once(*args: object, **kwargs: object) -> None:
        fired.append(True)
        refuse()

    monkeypatch.setattr(*hook, refuse_once)
    result = runner.invoke(app, args)
    assert fired, "the table-write fault never fired"
    assert result.exit_code != 0
    assert not _rows_files(tmp_path)


def test_tokenize_pass_through_publishes_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`deliver_outputs` publishes the staged quarantine rows right after its tables (AT-S1p3)."""
    monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    path = _write(tmp_path, _placed_config(tmp_path, "direct", strategy="tokenize"))
    probe = _drop(monkeypatch, drop=False, rows=1)
    result = runner.invoke(app, ["tokenize", str(path), "--vault", str(tmp_path / "tokens.db")])
    assert result.exit_code == 0, result.output
    (found,) = [p for p in _rows_files(tmp_path) if p.name == "rows.jsonl"]  # not a stage
    assert found.read_bytes() == probe.emitted
