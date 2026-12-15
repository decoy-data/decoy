"""The run card's `Generation` fact and the `--json` `generation_route` block (GEN-STREAM-ALL S4).

The engine reports `quality_metrics["generation_route"]`; the CLI shows the route word and the
decline codes, never a value. The fake below adds that metric to a real run's result so the card
is tested for each route without depending on which plan the engine would admit.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from decoy_engine import ExecutionResult
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

_DECLINE = {"table": "t", "column": "c", "code": "gen_legacy_derived"}


def _config(tmp_path: Path) -> Path:
    cfg = tmp_path / "gen.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "version": 2,
                "global_settings": {"seed": 1},
                "sources": {},
                "tables": [
                    {
                        "name": "t",
                        "row_count": 5,
                        "generate_columns": [
                            {"name": "n", "type": "sequence", "start": 1, "step": 1}
                        ],
                    }
                ],
                "targets": {
                    "t": {"type": "file", "format": "csv", "path": str(tmp_path / "t.csv")}
                },
            }
        ),
        encoding="utf-8",
    )
    return cfg


def _inject(monkeypatch: pytest.MonkeyPatch, block: dict | None) -> None:
    import decoy_engine

    real = decoy_engine.run_pipeline

    def _fake(*args, **kwargs):
        result = real(*args, **kwargs)
        metrics = dict(result.quality_metrics)
        metrics.pop("generation_route", None)
        if block is not None:
            metrics["generation_route"] = block
        return ExecutionResult(
            outputs=result.outputs,
            timings=result.timings,
            boundary_conversion_ms=result.boundary_conversion_ms,
            warnings=result.warnings,
            quality_metrics=metrics,
            table_kinds=result.table_kinds,
            row_errors=result.row_errors,
        )

    monkeypatch.setattr("decoy_engine.run_pipeline", _fake)


@pytest.mark.parametrize(
    ("block", "fact"),
    [
        ({"route": "streamed", "declines": []}, "streamed"),
        ({"route": "resident", "declines": []}, "resident"),
        (
            {"route": "legacy", "declines": [_DECLINE]},
            "legacy (t.c: gen_legacy_derived)",
        ),
        (
            {"route": "legacy", "declines": [_DECLINE, {**_DECLINE, "column": "d"}]},
            "legacy (t.c: gen_legacy_derived, +1 more)",
        ),
        # Held columns keep the streamed or resident route, so the card says "mixed".
        (
            {"route": "streamed", "declines": [_DECLINE]},
            "mixed: 1 whole-column (t.c: gen_legacy_derived)",
        ),
        (
            {
                "route": "resident",
                "declines": [{**_DECLINE, "column": c} for c in "abcde"],
            },
            "mixed: 5 whole-column (t.a: gen_legacy_derived, t.b: gen_legacy_derived, "
            "t.c: gen_legacy_derived, +2 more)",
        ),
    ],
)
def test_card_shows_generation_fact(tmp_path, monkeypatch, block, fact) -> None:
    _inject(monkeypatch, block)
    result = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native"])
    assert result.exit_code == 0, result.output
    # A long fact wraps inside the card box, so compare the text with the box edges removed.
    flat = " ".join(result.output.replace("│", " ").split())
    assert fact in flat


@pytest.mark.parametrize(
    "block",
    [
        {"route": "streamed", "declines": []},
        {"route": "resident", "declines": []},
        {"route": "legacy", "declines": [_DECLINE]},
        {"route": "streamed", "declines": [_DECLINE]},
        {"route": "resident", "declines": [_DECLINE]},
    ],
)
def test_json_carries_generation_route(tmp_path, monkeypatch, block) -> None:
    _inject(monkeypatch, block)
    result = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["generation_route"] == block


def test_absent_metric_shows_nothing(tmp_path, monkeypatch) -> None:
    _inject(monkeypatch, None)
    card = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native"])
    assert card.exit_code == 0, card.output
    assert "Generation" not in card.output
    out = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native", "--json"])
    assert "generation_route" not in json.loads(out.stdout)


def test_malformed_block_shows_nothing(tmp_path, monkeypatch) -> None:
    _inject(monkeypatch, {"route": "free text here", "declines": [{"code": True}]})
    card = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native"])
    assert card.exit_code == 0, card.output
    assert "Generation" not in card.output and "free text" not in card.output
    out = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native", "--json"])
    assert "generation_route" not in json.loads(out.stdout)


@pytest.mark.parametrize(
    "block",
    [
        {"route": "legacy", "declines": [{**_DECLINE, "code": "jane@example.com"}]},
        {"route": "legacy", "declines": []},
        {"route": "streamed", "declines": [], "extra": "x"},
        {"route": "streamed", "declines": [{**_DECLINE, "code": "gen_legacy_unregistered"}]},
        {"route": "streamed", "declines": [{**_DECLINE, "code": True}]},
        {"route": "free text", "declines": [_DECLINE]},
    ],
    ids=[
        "free-text-code",
        "legacy-no-declines",
        "unknown-key",
        "unregistered-code",
        "bool-code",
        "free-text-route",
    ],
)
def test_engine_refused_block_shows_nothing(tmp_path, monkeypatch, block) -> None:
    _inject(monkeypatch, block)
    card = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native"])
    assert card.exit_code == 0, card.output
    assert "Generation" not in card.output and "example.com" not in card.output
    out = runner.invoke(app, ["run", str(_config(tmp_path)), "--no-native", "--json"])
    assert "generation_route" not in json.loads(out.stdout)
    assert "example.com" not in out.stdout
