"""PRE-FREEZE F2: the CLI hands the engine one `RunTuning`, never the six old keywords.

AT-F2a and AT-F2e drive a real `decoy run --no-native` through `execute()`; only
`decoy_engine.run_pipeline` is spied (it still runs the real engine). AT-F2f is the same
check for `decoy.mask(native=False)`.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest
import yaml
from decoy_engine import RunTuning
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from tests.e2e.test_run_native import _hash_eligible_config

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

_OLD_KEYWORDS = (
    "chunked_dispatcher_enabled",
    "multi_table_dispatch_enabled",
    "unified_slice_enabled",
    "use_byte_estimate_routing",
    "use_probe_routing",
    "resident_fallback",
)


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    import decoy_engine

    seen: list[dict[str, object]] = []
    real: Callable[..., object] = decoy_engine.run_pipeline

    def spy(config: object, sources: object, **kwargs: object) -> object:
        seen.append(kwargs)
        return real(config, sources, **kwargs)

    monkeypatch.setattr(decoy_engine, "run_pipeline", spy)
    return seen


def test_at_f2a_no_native_runs_on_python_with_no_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out.csv").exists()


def test_at_f2e_no_native_reaches_the_engine_as_one_run_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy(monkeypatch)
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--no-native"])
    assert result.exit_code == 0, result.output
    (kwargs,) = seen
    assert kwargs["tuning"] == RunTuning(unified_slice=False, resident_fallback=True)
    assert not set(_OLD_KEYWORDS) & kwargs.keys()


def test_at_f2e_a_plain_run_gets_only_the_resident_fallback_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy(monkeypatch)
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config)])
    assert result.exit_code == 0, result.output
    (kwargs,) = seen
    assert kwargs["tuning"] == RunTuning(resident_fallback=True)
    assert not set(_OLD_KEYWORDS) & kwargs.keys()


def test_at_f2f_mask_native_false_reaches_the_engine_as_run_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy(monkeypatch)
    cfg = yaml.safe_load(_hash_eligible_config(tmp_path).read_text())
    frame = pd.DataFrame({"id": ["a", "b"], "email": ["a@x.com", "b@x.com"]})
    assert isinstance(decoy.mask(config=cfg, data=frame, native=False), pd.DataFrame)
    (kwargs,) = seen
    assert kwargs["tuning"] == RunTuning(unified_slice=False)
    assert not set(_OLD_KEYWORDS) & kwargs.keys()


def test_at_f2g_preview_no_native_reaches_the_engine_as_run_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.e2e.test_run_native import _generate_only_config

    seen = _spy(monkeypatch)
    config = _generate_only_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--rows", "2", "--no-native"])
    assert result.exit_code == 0, result.output
    (kwargs,) = seen
    assert kwargs["tuning"] == RunTuning(unified_slice=False)
    assert not set(_OLD_KEYWORDS) & kwargs.keys()


def test_at_f2g_preview_without_the_flag_keeps_the_engine_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.e2e.test_run_native import _generate_only_config

    seen = _spy(monkeypatch)
    config = _generate_only_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--rows", "2"])
    assert result.exit_code == 0, result.output
    (kwargs,) = seen
    assert kwargs["tuning"] == RunTuning()
