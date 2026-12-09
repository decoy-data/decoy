"""`decoy demo` compiles with the footer schema of its Parquet source, not with no facts."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from decoy_engine import plan as engine_plan
from decoy_engine.contracts.column_shape import NO_SOURCES

from decoy.cli.demo import _run_v2_mask


def test_demo_compiles_with_source_facts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    schema = pa.schema([("id", pa.int64()), ("balance", pa.float64())])
    source = tmp_path / "t.parquet"
    pq.write_table(
        pa.table({"id": [1, 2, 3], "balance": [1.5, 250.0, 99.9]}, schema=schema), source
    )
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": {"type": "file", "format": "parquet", "path": source.name}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "balance",
                        "strategy": "bucketize",
                        "provider_config": {"width": 100, "format": "lower"},
                    },
                ],
            }
        ],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
        },
    }
    pipeline = tmp_path / "pipeline.yaml"
    pipeline.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    seen: list[object] = []
    real = engine_plan.compile_plan

    def spy(*args: object, **kwargs: object) -> object:
        seen.append(kwargs["sources"])
        return real(*args, **kwargs)

    monkeypatch.setattr(engine_plan, "compile_plan", spy)
    _run_v2_mask(pipeline)

    (facts,) = seen
    assert facts != NO_SOURCES
    assert dict(facts.schemas) == {"t": schema}  # type: ignore[attr-defined]
    assert pq.read_table(tmp_path / "out.parquet").num_rows == 3
