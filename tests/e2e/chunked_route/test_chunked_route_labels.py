"""`decoy run --chunked` route label, native intent and companion cases.

PARQUET-CHUNKED-NULLABLE-INT S2 (AT-C6, AT-C11, AT-C12 companion cell, AT-C16). They share
the config helpers and the companion fixtures of `tests/e2e/test_run_native.py`.
"""

from __future__ import annotations

import json as _json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_USAGE
from tests.e2e.test_run_native import _hash_eligible_config, _requires_real_companion
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()


def _no_kernel_table(name: str, src: Path, out: Path) -> tuple[dict, dict, dict]:
    """A table the engine admits natively but that runs no kernel (`text_redact` has none)."""
    pd.DataFrame({"note": [f"call {i}" for i in range(6)]}).to_parquet(src, index=False)
    table = {"name": name, "columns": [{"name": "note", "strategy": "text_redact"}]}
    source = {"type": "file", "format": "parquet", "path": str(src)}
    target = {"type": "file", "format": "csv", "path": str(out)}
    return table, source, target


def _chunked_labels(
    tmp_path: Path, *, native: bool, no_kernel: bool, flags: tuple[str, ...] = ()
) -> dict:
    """Run a one- or two-table `--chunked` job and return its `--json` document."""
    cfg = _json.loads(_json.dumps(yaml.safe_load(_hash_eligible_config(tmp_path).read_text())))
    if no_kernel:
        table, source, target = _no_kernel_table(
            "notes", tmp_path / "note.parquet", tmp_path / "note_out.csv"
        )
        if native:  # one native table beside the no-kernel one
            cfg["tables"].append(table)
            cfg["sources"]["notes"] = source
            cfg["targets"]["notes"] = target
        else:
            cfg["tables"] = [table]
            cfg["sources"] = {"notes": source}
            cfg["targets"] = {"notes": target}
    path = tmp_path / "chunked.yaml"
    path.write_text(yaml.dump(cfg))
    result = runner.invoke(app, ["run", str(path), "--chunked", "--json", *flags])
    assert result.exit_code == 0, result.output
    return _json.loads(result.stdout)


def test_chunked_label_is_arrow_for_an_admitted_table_with_no_kernel(tmp_path: Path):
    # Engine #1102: a table whose columns ran on Arrow in Python reads `arrow`, not `python`.
    payload = _chunked_labels(tmp_path, native=False, no_kernel=True)
    assert payload["native_route"]["applicable"] is True
    assert payload["native_route"]["state"] == "arrow"
    assert payload["native_route"]["label"] == "chunked (arrow)"


def test_chunked_label_is_python_without_a_companion(tmp_path: Path, force_absent_companion: None):
    # A default run refuses without a companion (COMPANION-REQUIRED); `--no-native` is the route.
    payload = _chunked_labels(tmp_path, native=True, no_kernel=False, flags=("--no-native",))
    assert payload["native_route"]["label"] == "chunked (python)"


@_requires_real_companion
def test_chunked_label_is_native_with_a_companion(tmp_path: Path):
    payload = _chunked_labels(tmp_path, native=True, no_kernel=False)
    assert payload["native_route"]["applicable"] is True
    assert payload["native_route"]["state"] == "native"
    assert payload["native_route"]["label"] == "chunked (native)"


@_requires_real_companion
def test_chunked_label_is_native_for_a_compiled_table_beside_an_arrow_text_table(tmp_path: Path):
    # Engine 0.28.18: compiled plus Arrow `text_redact` reads `native`; `mixed` needs a Python table.
    payload = _chunked_labels(tmp_path, native=True, no_kernel=True)
    assert payload["native_route"]["label"] == "chunked (native)"


def test_native_with_chunked_says_the_chunked_text(tmp_path: Path):
    """AT-C11: the refusal keeps its code; the flag table makes it exit 2 with the table text."""
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--native", "--chunked", "--json"])
    assert result.exit_code == EXIT_USAGE
    payload = _json.loads(result.stdout)
    assert payload["code"] == "native_require_not_a_candidate"
    assert "--native and --chunked are mutually exclusive." in payload["error"]
    assert "could never show" not in payload["error"]
    assert not (tmp_path / "out.csv").exists()


def _capture_metrics(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """The `quality_metrics` of each `run_pipeline` call, in call order."""
    import decoy_engine

    seen: list[dict] = []
    real = decoy_engine.run_pipeline

    def spy(config, sources, **kwargs):
        result = real(config, sources, **kwargs)
        seen.append(result.quality_metrics)
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", spy)
    return seen


def test_no_native_chunked_runs_the_oracle_leg_and_matches_the_default_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """AT-C12 companion cell (M-C6): `--no-native` reroutes every table with a recorded
    reason, runs no kernel, and changes no output byte."""
    from decoy_engine import reasons, route_summary

    config = _hash_eligible_config(tmp_path)
    out = tmp_path / "out.csv"
    seen = _capture_metrics(monkeypatch)
    default = runner.invoke(app, ["run", str(config), "--chunked", "--json"])
    assert default.exit_code == 0, default.output
    default_bytes = out.read_bytes()
    out.unlink()
    seen.clear()
    result = runner.invoke(app, ["run", str(config), "--chunked", "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    (metrics,) = seen
    block = metrics["chunked_route"]
    assert block["native_admitted"] is False
    assert block["reroute_reason"] == reasons.route.NATIVE_OFF_REQUESTED
    assert route_summary(metrics).compiled_kernel_ran is False
    assert _json.loads(result.stdout)["native_route"]["label"] == "chunked (python)"
    assert out.read_bytes() == default_bytes


def test_broken_companion_does_not_refuse_a_chunked_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """AT-C16: a companion that imports but cannot report its ABI does not refuse a chunked
    run (the gate does not classify it), and the engine falls back to pandas, so the label says
    so. The companion is simulated at its import boundary, a package whose `_kernel` raises."""
    import importlib.machinery
    import types

    package = types.ModuleType("decoy_engine_native")
    package.__spec__ = importlib.machinery.ModuleSpec("decoy_engine_native", None)
    package.__path__ = []
    kernel = types.ModuleType("decoy_engine_native._kernel")

    def _abi_version():
        raise RuntimeError("broken companion")

    kernel.abi_version = _abi_version
    package._kernel = kernel
    monkeypatch.setitem(sys.modules, "decoy_engine_native", package)
    monkeypatch.setitem(sys.modules, "decoy_engine_native._kernel", kernel)
    config = _hash_eligible_config(tmp_path)
    out = tmp_path / "out.csv"
    result = runner.invoke(app, ["run", str(config), "--chunked", "--json"])
    assert result.exit_code == 0, result.output
    assert _json.loads(result.stdout)["native_route"]["label"] == "chunked (python)"
    chunked_bytes = out.read_bytes()
    out.unlink()
    result = runner.invoke(app, ["run", str(config), "--chunked", "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    assert out.read_bytes() == chunked_bytes


@_requires_real_companion
def test_chunked_label_is_mixed_for_one_table_with_native_and_python_columns(tmp_path: Path):
    """Engine 0.28.11 (#941): a native `truncate` column and a Python-only `categorical` column
    in ONE table. The route named is the route that ran, so the label is mixed, not native."""
    src = tmp_path / "mix.parquet"
    pd.DataFrame(
        {
            "a": [f"user{i}@x.com" for i in range(12)],
            "f": ["2020-03-15"] * 12,
            "p": list(range(12)),
        }
    ).to_parquet(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"mix": {"type": "file", "format": "parquet", "path": str(src)}},
        "tables": [
            {
                "name": "mix",
                "columns": [
                    {
                        "name": "a",
                        "strategy": "truncate",
                        "provider_config": {"length": 5, "keep": "head"},
                    },
                    {
                        "name": "f",
                        "strategy": "categorical",
                        "deterministic": True,
                        "namespace": "force_oracle/f",
                        "provider_config": {"categories": [1, 2, 3]},
                    },
                    {"name": "p", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {"mix": {"type": "file", "format": "csv", "path": str(tmp_path / "mix.csv")}},
    }
    path = tmp_path / "mixed.yaml"
    path.write_text(yaml.dump(cfg))
    result = runner.invoke(app, ["run", str(path), "--chunked", "--json"])
    assert result.exit_code == 0, result.output
    assert _json.loads(result.stdout)["native_route"]["label"] == "chunked (mixed)"
