"""ROA C1: the card, `--json` and the run result report the engine's route view.

Each shape runs twice (human card, then `--json`) on the Python leg and on the real-companion
leg. The `quality_metrics` come from the real `run_pipeline` call, so the engine's
`route_summary` is the oracle and the CLI only has to agree with it (engine #1095, #1102).
Plan: ROUTE-OUTPUT-AGREE C1, section 3.2.
"""

from __future__ import annotations

import json as _json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from decoy_engine import route_summary
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.test_run_native import _hash_eligible_config, _requires_real_companion
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()
ROUTE_LINE = re.compile(r"^[│ ]*Route\s+(?P<label>.+?)\s*│?\s*$", re.MULTILINE)


def _three_tables(tmp_path: Path) -> Path:
    cfg = yaml.safe_load(_hash_eligible_config(tmp_path).read_text())
    for name in ("orders", "items"):
        src = tmp_path / f"{name}.parquet"
        pd.DataFrame({"id": [1, 2, 3], "email": ["a@x.com", "b@x.com", "c@x.com"]}).to_parquet(
            src, index=False
        )
        cfg["sources"][name] = {"type": "file", "format": "parquet", "path": str(src)}
        cfg["tables"].append(
            {
                "name": name,
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "email", "strategy": "hash", "namespace": "email_ns"},
                ],
            }
        )
        cfg["targets"][name] = {
            "type": "file",
            "format": "csv",
            "path": str(tmp_path / f"{name}_out.csv"),
        }
    path = tmp_path / "three.yaml"
    path.write_text(yaml.dump(cfg))
    return path


def _write(tmp_path: Path, cfg: dict) -> Path:
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg))
    return path


def _csv_target(tmp_path: Path, name: str) -> dict:
    return {"type": "file", "format": "csv", "path": str(tmp_path / f"{name}.out.csv")}


def _parquet(tmp_path: Path, name: str, table: pa.Table) -> dict:
    path = tmp_path / f"{name}.parquet"
    pq.write_table(table, path)
    return {"type": "file", "format": "parquet", "path": str(path)}


def _hash(name: str, ns: str) -> dict:
    return {"name": name, "strategy": "hash", "namespace": ns}


def _fk_config(tmp_path: Path, *, faker: bool, policy: str = "preserve") -> dict:
    """Parent `P` and child `C` joined on `k`. `faker` adds the scalar faker column of engine
    `tests/parity/test_phase_d_faker_seq.py`; without it the keys are the text-key shape of
    `tests/e2e/run_stream/test_lazy_fk_shapes.py`."""
    if faker:
        parent = pa.table({"f": ["a", "b", None, "c"], "k": ["k1", "k2", "k3", "k4"]})
        child = pa.table({"k": ["k1", "k2", "k9"]})
        pcols = [
            {
                "name": "f",
                "strategy": "faker",
                "provider": "person_first_name",
                "deterministic": True,
                "pool_size": 40,
                "namespace": "ns_f",
            },
            _hash("k", "ns_k"),
        ]
    else:
        keys = [f"k{i}" for i in range(300)]
        parent, child = pa.table({"k": keys}), pa.table({"k": keys})
        pcols = [{**_hash("k", "ns_k"), "dtype": "string"}]
    return {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"P": _parquet(tmp_path, "P", parent), "C": _parquet(tmp_path, "C", child)},
        "targets": {"P": _csv_target(tmp_path, "P"), "C": _csv_target(tmp_path, "C")},
        "tables": [
            {"name": "P", "columns": pcols},
            {"name": "C", "columns": [{**_hash("k", "ns_k"), "dtype": "string"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "P", "columns": ["k"]},
                "children": [{"table": "C", "columns": ["k"]}],
                "orphan_policy": policy,
                "namespace": "ns_k",
            }
        ],
    }


def _generate_and_mask(tmp_path: Path, *, all_null: bool) -> dict:
    """A generated parent `people` and a masked child `accounts`, as engine
    `tests/parity/_f2_mixed_support.py`. `all_null` adds the all-null generate column of
    `test_phase_f_fr0_mixed_stitch.py`, which the mixed route declines at run time."""
    keys = [str(i % 5) for i in range(40)]
    child = pa.table(
        {
            "person_id": pa.array(keys, pa.string()),
            "email": [f"u{i}@example.com" for i in range(40)],
            "note": [f"note-{i}" for i in range(40)],
        }
    )
    columns = [{"name": "id", "type": "sequence", "start": 0, "step": 1}]
    if all_null:
        columns.append(
            {"name": "allnull", "type": "faker", "faker_type": "city", "null_probability": 1.0}
        )
    return {
        "version": 2,
        "global_settings": {"seed": 20261017, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": _parquet(tmp_path, "accounts", child)},
        "targets": {
            "people": _csv_target(tmp_path, "people"),
            "accounts": _csv_target(tmp_path, "accounts"),
        },
        "tables": [
            {"name": "people", "row_count": 5, "generate_columns": columns},
            {
                "name": "accounts",
                "columns": [
                    {"name": "person_id", "strategy": "passthrough"},
                    _hash("email", "ns_email"),
                    {"name": "note", "strategy": "redact"},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "people", "columns": ["id"]},
                "children": [{"table": "accounts", "columns": ["person_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ns_people",
            }
        ],
    }


@dataclass(frozen=True)
class Shape:
    """One run shape: its config, the flags that reach it, the engine kwargs and routing flag
    that make a small fixture take the route, and what the engine must report for it."""

    build: Callable[[Path], Path]
    flags: tuple[str, ...] = ()
    engine_kwargs: dict = field(default_factory=dict)
    byte_estimate_off: bool = False
    route: str | None = ""
    planned: str | None = None
    transitions: tuple[tuple[str, str, str], ...] = ()


_SMALL_CHUNKS = {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 7}

SHAPES = {
    "full_frame": Shape(_hash_eligible_config, route="full_frame"),
    "chunked_one": Shape(_hash_eligible_config, ("--chunked",), route="chunked"),
    "chunked_three": Shape(_three_tables, ("--chunked",), route="chunked"),
    "chunked_auto_split": Shape(
        _three_tables, engine_kwargs={"auto_chunk_threshold_rows": 1}, route="chunked"
    ),
    "sequential": Shape(
        lambda p: _write(p, _fk_config(p, faker=True)), byte_estimate_off=True, route="sequential"
    ),
    "out_of_core": Shape(lambda p: _write(p, _fk_config(p, faker=False)), route="out_of_core"),
    "out_of_core_stream": Shape(
        # A `--chunked` FK stream needs the `remap` orphan policy.
        lambda p: _write(p, _fk_config(p, faker=False, policy="remap")),
        ("--chunked",),
        # No CLI path reaches the engine canary's out_of_core stream
        # (`tests/security/test_output_metadata_canary.py`, `stream_with_sink`): `--chunked` on
        # this FK job runs the chunked FK route. The cell asserts the CLI agrees with the engine's
        # `route_summary` for whatever route ran, not a fixed route name.
        route=None,
    ),
    "generate_and_mask": Shape(
        lambda p: _write(p, _generate_and_mask(p, all_null=False)),
        engine_kwargs=_SMALL_CHUNKS,
        route="mixed",
        planned="mixed",
    ),
    "mixed_declined": Shape(
        lambda p: _write(p, _generate_and_mask(p, all_null=True)),
        engine_kwargs=_SMALL_CHUNKS,
        route="full_frame",
        planned="mixed",
        transitions=(("mixed", "full_frame", "mixed_runtime_declined"),),
    ),
}


def _capture(monkeypatch: pytest.MonkeyPatch, shape: Shape) -> list[dict]:
    """Record each run's `quality_metrics`, and add the engine keywords that make a small
    fixture take the route (the CLI has no flag for them)."""
    import decoy_engine

    seen: list[dict] = []
    real = decoy_engine.run_pipeline

    def spy(config, sources, **kwargs):
        result = real(config, sources, **{**kwargs, **shape.engine_kwargs})
        seen.append(result.quality_metrics)
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", spy)
    if shape.byte_estimate_off:
        from decoy_engine.execution import _pipeline_routing

        monkeypatch.setattr(_pipeline_routing, "USE_BYTE_ESTIMATE_ROUTING", False)
    return seen


def _agree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, flags: tuple[str, ...]):
    shape = SHAPES[name]
    config = shape.build(tmp_path)
    seen = _capture(monkeypatch, shape)

    human = runner.invoke(app, ["run", str(config), *shape.flags, *flags])
    assert human.exit_code == 0, human.output
    card = ROUTE_LINE.search(human.stdout)
    assert card is not None, human.stdout

    for out in tmp_path.glob("*out.csv"):
        out.unlink()
    seen.clear()
    as_json = runner.invoke(app, ["run", str(config), *shape.flags, *flags, "--json"])
    assert as_json.exit_code == 0, as_json.output
    payload = _json.loads(as_json.stdout)
    summary = route_summary(seen[-1])

    # The route precondition comes first: a fixture on the wrong route proves nothing.
    assert summary.label is not None and summary.planned_route is not None
    if shape.route is not None:
        assert summary.label.split(" ")[0] == shape.route, summary.label
    if shape.planned is not None:
        assert summary.planned_route == shape.planned
    assert tuple((t["from_route"], t["to_route"], t["code"]) for t in summary.transitions) == (
        shape.transitions
    )
    if shape.transitions:
        assert summary.label.endswith(", planned mixed: mixed_runtime_declined")

    assert card.group("label") == summary.label
    native_route = payload["native_route"]
    assert native_route["label"] == summary.label
    assert native_route["planned_route"] == summary.planned_route
    assert native_route["transitions"] == list(summary.transitions)
    assert native_route["applicable"] is (summary.native_applicable is True)
    assert native_route["state"] == summary.native_state
    result_route = payload["result"]["route"]
    assert result_route["native"] == {
        "applicable": native_route["applicable"],
        "state": native_route["state"],
    }
    # The run record names a mixed route `other`.
    assert result_route["execution_mode"] == (
        "other" if shape.route == "mixed" else summary.label.split(" ")[0]
    )
    return summary


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_card_json_and_result_agree_with_engine_on_python(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    summary = _agree(tmp_path, monkeypatch, shape, ("--no-native",))
    assert summary.compiled_kernel_ran is False
    if shape == "sequential":
        # Main returns the bare `sequential` and a null state for this shape.
        assert summary.label == "sequential (python)"
        assert summary.native_state == "python"
    if shape in ("full_frame", "chunked_one", "chunked_three"):
        assert summary.native_state == "python"


@_requires_real_companion
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_card_json_and_result_agree_with_engine_on_native(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    summary = _agree(tmp_path, monkeypatch, shape, ())
    if shape in ("full_frame", "chunked_one", "chunked_three", "sequential"):
        assert summary.compiled_kernel_ran is True
