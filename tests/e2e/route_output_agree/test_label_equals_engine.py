"""ROA C1: the card, `--json` and the run result report the engine's route view.

Each shape runs twice (human card, then `--json`) on the Python leg and on the real-companion
leg. The `quality_metrics` come from the real `run_pipeline` call, so the engine's
`route_summary` is the oracle and the CLI only has to agree with it (engine #1095, #1102).
Plan: ROUTE-OUTPUT-AGREE C1, section 3.2.
"""

from __future__ import annotations

import json as _json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml
from decoy_engine import route_summary
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.test_run_native import _hash_eligible_config, _requires_real_companion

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


SHAPES = {
    "full_frame": (lambda p: _hash_eligible_config(p), ()),
    "chunked_one": (lambda p: _hash_eligible_config(p), ("--chunked",)),
    "chunked_three": (_three_tables, ("--chunked",)),
}


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    import decoy_engine

    seen: list[dict] = []
    real = decoy_engine.run_pipeline

    def spy(config, sources, **kwargs):
        result = real(config, sources, **kwargs)
        seen.append(result.quality_metrics)
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", spy)
    return seen


def _agree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: str, flags: tuple[str, ...]):
    build, shape_flags = SHAPES[shape]
    config = build(tmp_path)
    seen = _capture(monkeypatch)

    human = runner.invoke(app, ["run", str(config), *shape_flags, *flags])
    assert human.exit_code == 0, human.output
    card = ROUTE_LINE.search(human.stdout)
    assert card is not None, human.stdout

    for out in tmp_path.glob("*out.csv"):
        out.unlink()
    seen.clear()
    as_json = runner.invoke(app, ["run", str(config), *shape_flags, *flags, "--json"])
    assert as_json.exit_code == 0, as_json.output
    payload = _json.loads(as_json.stdout)
    summary = route_summary(seen[-1])

    assert summary.label is not None and summary.planned_route is not None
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
    assert summary.label.split(" ")[0] == result_route["execution_mode"]
    return summary


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_card_json_and_result_agree_with_engine_on_python(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    summary = _agree(tmp_path, monkeypatch, shape, ("--no-native",))
    assert summary.compiled_kernel_ran is False
    assert summary.native_state == "python"


@_requires_real_companion
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_card_json_and_result_agree_with_engine_on_native(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    summary = _agree(tmp_path, monkeypatch, shape, ())
    assert summary.compiled_kernel_ran is True
