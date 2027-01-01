"""S1b-3 SINK-SURFACE (AT-S1f, g, k): what a run says about its sink, and the routes around it.

AT-S1f reads the wire value (`/result/route/sink`) and the run card's `Sink` fact for each reason
code. The cells that stream first prove it through the `TargetSink` spy.
"""

from __future__ import annotations

import importlib.util
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from click.testing import Result

from decoy.__main__ import app
from decoy.cli.run._sink_policy import CLOUD, LARGE_TEXT, POST_SCAN, TARGET_FORMAT, VAULT
from tests.csv_sources import csv_source, file_source
from tests.e2e.delivery_sink._support import document, latest, run, runner, runs
from tests.e2e.run_stream._support import fk_build, install_probe, spy_sink
from tests.e2e.run_stream.test_sink_run import _fk_project
from tests.e2e.run_stream.test_sink_wiring import FORCE_OFF, _assert_streamed, _project, posix
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

pytestmark = posix

ZIP = "t.csv.zip"  # an archive CSV: the chunked writer cannot stream it (the target_format arm)


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


def _csv_cfg(root: Path, names: tuple[str, ...] = ("t",)) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {},
        "tables": [],
        "targets": {},
    }
    for name in names:
        src = root / f"{name}.in.csv"
        src.write_text("code\n" + "".join(f"v{i}\n" for i in range(8)), encoding="utf-8")
        cfg["sources"][name] = csv_source(src)
        cfg["tables"].append({"name": name, "columns": [{"name": "code", "strategy": "redact"}]})
        cfg["targets"][name] = {"type": "file", "format": "csv", "path": f"{name}.csv"}
    return cfg


def _save(root: Path, cfg: dict[str, Any]) -> Path:
    yml = root / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _large_text_cfg(root: Path, names: tuple[str, ...], targets: dict[str, str]) -> dict[str, Any]:
    """Parquet sources with a `large_string` passthrough column whose values fit `string`."""
    cfg = _csv_cfg(root, ())
    for name in names:
        path = root / f"{name}.in.parquet"
        values = pa.array([f"v{i % 7}" for i in range(300)], pa.large_string())
        pq.write_table(pa.table({"id": list(range(300)), "x": values}), path, row_group_size=60)
        cfg["sources"][name] = file_source(path, "parquet")
        columns = [{"name": c, "strategy": "passthrough"} for c in ("id", "x")]
        cfg["tables"].append({"name": name, "columns": columns})
        fmt = "parquet" if targets[name].endswith(".parquet") else "csv"
        cfg["targets"][name] = {"type": "file", "format": fmt, "path": targets[name]}
    return cfg


# One cell per reason code that `execute` can reach. Each returns the config and the extra args.
Cell = Callable[[Path], tuple[Path, tuple[str, ...]]]


def _vault_cell(root: Path) -> tuple[Path, tuple[str, ...]]:
    cfg = _csv_cfg(root)
    cfg["tables"][0]["columns"] = [
        {"name": "code", "strategy": "hash", "namespace": "c", "vault": True}
    ]
    return _save(root, cfg), ("--vault", str(root / "v.bin"))


def _post_scan_cell(root: Path) -> tuple[Path, tuple[str, ...]]:
    return _fk_project(root, text_keys=True), ("--check-output",)  # a linked job that stays held


def _target_format_cell(root: Path) -> tuple[Path, tuple[str, ...]]:
    cfg = _csv_cfg(root)
    cfg["targets"]["t"]["path"] = ZIP
    return _save(root, cfg), ()


def _large_text_cell(root: Path) -> tuple[Path, tuple[str, ...]]:
    return _save(root, _large_text_cfg(root, ("t",), {"t": "t.parquet"})), ()


CODE_CELLS: dict[str, Cell] = {
    VAULT: _vault_cell,
    POST_SCAN: _post_scan_cell,
    TARGET_FORMAT: _target_format_cell,
    LARGE_TEXT: _large_text_cell,
}


def _fk(root: Path, *, vault: bool = False, target: str | None = None) -> Path:
    """The parent and child relationship job, as a plain config beside its data."""
    src, out = root / "src", root / "out"
    src.mkdir(parents=True)
    out.mkdir()
    extra = None
    if target is not None:
        extra = {
            "targets": {
                "a": {"type": "file", "format": "csv", "path": target},
                "b": {"type": "file", "format": "csv", "path": "b.csv"},
            }
        }
    config, _ = fk_build(src, vault=vault, extra=extra)(out)
    return config


def _overlap_vault_and_post_scan(root: Path) -> tuple[Path, tuple[str, ...]]:
    return _fk(root, vault=True), ("--vault", str(root / "v.bin"))


def _overlap_post_scan_and_format(root: Path) -> tuple[Path, tuple[str, ...]]:
    return _fk(root, target="a.csv.zip"), ("--check-output",)


def _overlap_format_and_large_text(root: Path) -> tuple[Path, tuple[str, ...]]:
    cfg = _large_text_cfg(root, ("t1", "t2"), {"t1": "t1.csv.zip", "t2": "t2.parquet"})
    return _save(root, cfg), ()


OVERLAPS: dict[str, tuple[Cell, str]] = {
    "vault_and_post_scan": (_overlap_vault_and_post_scan, VAULT),
    "post_scan_and_format": (_overlap_post_scan_and_format, POST_SCAN),
    "format_and_large_text": (_overlap_format_and_large_text, TARGET_FORMAT),
}


def _route(result: Result) -> dict[str, Any]:
    route = document(result)["route"]
    assert isinstance(route, dict)
    return route


def _output_dir(result: Result) -> Path:
    """Where the run put its files: the run folder, not the folder of the YAML."""
    return Path(json.loads(result.output[result.output.index("{") :])["output_dir"])


def _card(yml: Path, args: tuple[str, ...]) -> str:
    return runner.invoke(app, ["run", str(yml), *args]).output


def _assert_says(yml: Path, args: tuple[str, ...], code: str) -> None:
    """The `--json` field and the run card name the same code."""
    result = run(yml, *args)
    assert result.exit_code == 0, result.output
    assert _route(result).get("sink") == code
    if "--vault" in args:  # a vault is never overwritten: the card run needs a fresh path
        Path(args[args.index("--vault") + 1]).unlink()
    card = _card(yml, args)
    assert re.search(rf"Sink\W+{re.escape(code)}\b", card), card


@pytest.mark.parametrize("code", list(CODE_CELLS))
def test_at_s1f_each_reason_code_is_the_wire_value_and_the_card_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    install_probe(monkeypatch, chunk_rows=50)
    yml, args = CODE_CELLS[code](tmp_path)
    _assert_says(yml, args, code)


def test_at_s1f_a_streamed_run_says_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    yml = _project(tmp_path)
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    result = run(yml)
    _assert_streamed(spy, ["t1", "t2"])
    assert result.exit_code == 0, result.output
    assert _route(result).get("sink") == "used"
    assert re.search(r"Sink\W+used\b", _card(yml, ()))


@pytest.mark.parametrize("name", list(OVERLAPS))
def test_at_s1f_when_two_conditions_hold_the_first_in_order_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    install_probe(monkeypatch, chunk_rows=50)
    build, code = OVERLAPS[name]
    yml, args = build(tmp_path)
    _assert_says(yml, args, code)


def test_at_s1f_the_large_text_run_delivers_the_schema_a_run_without_the_sink_delivers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_probe(monkeypatch, chunk_rows=50)
    with_arm, args = _large_text_cell(tmp_path / "arm")
    first = run(with_arm, *args)
    assert first.exit_code == 0, first.output
    with mock.patch(FORCE_OFF, return_value=VAULT):
        without, _ = _large_text_cell(tmp_path / "off")
        second = run(without, *args)
        assert second.exit_code == 0, second.output
    got = pq.read_table(_output_dir(first) / "t.parquet")
    want = pq.read_table(_output_dir(second) / "t.parquet")
    assert got.schema == want.schema
    assert got.to_pylist() == want.to_pylist()


def test_at_s1f_a_refusal_staging_the_quarantine_names_no_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine got no sink, so the failure document must not say `used`."""
    import decoy_engine

    from decoy.cli.io import DeliverySink

    calls: list[bool] = []
    real_run = decoy_engine.run_pipeline
    monkeypatch.setattr(
        decoy_engine, "run_pipeline", lambda *a, **k: calls.append(True) or real_run(*a, **k)
    )

    def refuse(self: DeliverySink, config: object) -> object:
        raise OSError("no slot")

    monkeypatch.setattr(DeliverySink, "place_quarantine", refuse)
    yml = _save(tmp_path, _csv_cfg(tmp_path))
    result = run(yml)
    assert result.exit_code != 0, result.output
    assert calls == []
    assert "sink" not in _route(result)


def test_at_s1f_a_cloud_target_is_refused_before_the_run_and_names_no_sink(tmp_path: Path) -> None:
    cfg = _csv_cfg(tmp_path)
    cfg["targets"]["t"] = {
        "type": "s3",
        "format": "csv",
        "bucket": "b",
        "region": "us-east-1",
        "key": "d/t.csv",
    }
    yml = _save(tmp_path, cfg)
    result = run(yml)
    assert result.exit_code != 0, result.output
    assert "sink" not in _route(result)
    assert not re.search(r"Sink\W", _card(yml, ()))
    # The arm exists for a caller that skips the early refusal; `execute` never reaches it.
    assert CLOUD not in CODE_CELLS


def test_at_s1f_a_refusal_before_execute_keeps_todays_wire_form(tmp_path: Path) -> None:
    cfg = _csv_cfg(tmp_path)
    cfg["sources"]["t"]["path"] = str(tmp_path / "absent.csv")
    yml = _save(tmp_path, cfg)
    result = run(yml)
    assert result.exit_code != 0, result.output
    assert "sink" not in _route(result)
    assert not re.search(r"Sink\W", _card(yml, ()))


def test_at_s1f_a_chunked_run_says_used(tmp_path: Path) -> None:
    """RUN-STREAM S2a: `--chunked` is the strict stream of the same call, so it passes the sink and
    reports the decision like any run (it made none before)."""
    yml = _save(tmp_path, _csv_cfg(tmp_path))
    result = run(yml, "--chunked", "--chunk-size", "3")
    assert result.exit_code == 0, result.output
    assert _route(result).get("sink") == "used"


# AT-S1g: --native on a sink run ----------------------------------------------------------------

_COMPANION = importlib.util.find_spec("decoy_engine_native") is not None
native = pytest.mark.skipif(not _COMPANION, reason="needs a real compiled companion")
NATIVE_COLUMNS = [
    {"name": "id", "strategy": "passthrough"},
    {"name": "email", "strategy": "faker", "provider": "person_email"},
]


def _native_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "pipelines" / "orders").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    data = root / "people.parquet"
    rows = {"id": list(range(2000)), "email": [f"u{i}@example.invalid" for i in range(2000)]}
    pq.write_table(pa.table(rows), data, row_group_size=250)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 5, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": file_source(data, "parquet")},
        "tables": [{"name": "people", "columns": NATIVE_COLUMNS}],
        "targets": {"people": {"type": "file", "format": "csv", "path": "people.csv"}},
    }
    yml = root / "pipelines" / "orders" / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _delivered_files(root: Path) -> list[Path]:
    return sorted(p for p in (root / "out").rglob("*.csv") if p.is_file())


@native
def test_at_s1g_a_native_sink_run_delivers_and_names_a_native_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _native_project(tmp_path)
    install_probe(monkeypatch, chunk_rows=250)
    spy = spy_sink(monkeypatch)
    result = run(yml, "--native")
    _assert_streamed(spy, ["people"])
    assert result.exit_code == 0, result.output
    assert _route(result).get("sink") == "used"
    payload = json.loads(result.output[result.output.index("{") :])
    assert payload["native_route"]["state"] in ("native", "mixed")
    assert [p.name for p in _delivered_files(yml.parents[2])] == ["people.csv"]


@native
def test_at_s1g_a_native_refusal_after_the_engine_streamed_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy._native_gate import RouteClassification
    from decoy.cli.io import TargetSink

    yml = _native_project(tmp_path)
    root = yml.parents[2]
    install_probe(monkeypatch, chunk_rows=250)
    spy = spy_sink(monkeypatch)
    committed: list[bool] = []
    real_commit = TargetSink.commit

    def commit(self: TargetSink) -> None:
        committed.append(True)
        real_commit(self)

    monkeypatch.setattr(TargetSink, "commit", commit)
    # The seam: the engine ran, but no compiled kernel is on the record.
    monkeypatch.setattr(
        "decoy.cli.run._execute._native_gate.classify_route",
        lambda *args, **kwargs: RouteClassification(
            applicable=True, state="python", label="full_frame (python)"
        ),
    )
    result = run(yml, "--native")
    _assert_streamed(spy, ["people"])
    assert committed, "the engine never committed to the sink"
    assert result.exit_code != 0, result.output
    assert "native_require_no_evidence" in result.output
    assert _delivered_files(root) == [] and runs(root) == [] and latest(root) is None


# AT-S1k: generate tables go through the sink, byte for byte --------------------------------------


def _generate_cfg(root: Path, *, mixed: bool) -> dict[str, Any]:
    cfg = _csv_cfg(root, ("p",) if mixed else ())
    cfg["tables"].append(
        {
            "name": "g",
            "row_count": 25,
            "generate_columns": [
                {"name": "n", "type": "sequence", "start": 1},
                {"name": "k", "type": "categorical", "categories": ["a", "b", "c"]},
            ],
        }
    )
    cfg["targets"]["g"] = {"type": "file", "format": "csv", "path": "g.csv"}
    return cfg


@pytest.mark.parametrize("mixed", [False, True], ids=["generate_only", "generate_and_mask"])
def test_at_s1k_generate_tables_reach_the_target_through_the_sink(
    tmp_path: Path, mixed: bool
) -> None:
    sink_yml = _save(tmp_path / "sink", _generate_cfg(tmp_path / "sink", mixed=mixed))
    result = run(sink_yml)
    assert result.exit_code == 0, result.output
    assert _route(result).get("sink") == "used"
    with mock.patch(FORCE_OFF, return_value=VAULT):
        plain_yml = _save(tmp_path / "plain", _generate_cfg(tmp_path / "plain", mixed=mixed))
        plain = run(plain_yml)
        assert plain.exit_code == 0
    names = ["g.csv", "p.csv"] if mixed else ["g.csv"]
    for name in names:
        got = (_output_dir(result) / name).read_bytes()
        assert got and got == (_output_dir(plain) / name).read_bytes(), name
