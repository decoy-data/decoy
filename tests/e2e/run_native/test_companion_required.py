"""COMPANION-REQUIRED S1: a default `decoy run` and `decoy.mask()` refuse without a healthy
native companion; `--no-native` / `native=False` is the only opt-out.

Every test here carries the `companion_requirement` marker, so the autouse waiver in
`tests/conftest.py` is off and the real check runs. "Absent" is genuine absence
(`force_absent_companion`); "broken" stubs `decoy._native_gate._probe_status`.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from decoy_engine import NativeCompanionStatus
from typer.testing import CliRunner, Result

import decoy
from decoy import _native_gate
from decoy.__main__ import app
from decoy._native_gate import NativeIntent
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from tests.e2e.test_duckdb_source import _config as _duckdb_config
from tests.e2e.test_duckdb_source import _make_duckdb
from tests.e2e.test_run_native import _generate_only_config, _hash_eligible_config

pytestmark = [pytest.mark.companion_requirement, pytest.mark.usefixtures("mask_secret")]

runner = CliRunner()

SENTINEL = "SECRET_SENTINEL_9f3a/never/printed"
_ABI = "decoy-native-abi-2"
_COMPANION_IMPORTS = importlib.util.find_spec("decoy_engine_native") is not None


def _status(*, ok: bool) -> NativeCompanionStatus:
    return NativeCompanionStatus(
        present=True,
        ok=ok,
        abi_expected=_ABI,
        abi_actual=_ABI if ok else SENTINEL,
        version="9.9.9",
        reason="ok" if ok else "abi-mismatch",
        cause=None if ok else RuntimeError(SENTINEL),
    )


def _stub_probe(monkeypatch: pytest.MonkeyPatch, status: NativeCompanionStatus) -> None:
    monkeypatch.setattr("decoy._native_gate._probe_status", lambda: status)


class _Calls:
    """Wrap named callables so a test can tell whether anything that reads rows ran."""

    def __init__(self) -> None:
        self.names: list[str] = []

    def watch(self, monkeypatch: pytest.MonkeyPatch, target: str) -> None:
        module_path, _, attr = target.rpartition(".")
        module = __import__(module_path, fromlist=[attr])
        real = getattr(module, attr)

        def _spy(*args: object, **kwargs: object) -> object:
            self.names.append(target)
            return real(*args, **kwargs)

        monkeypatch.setattr(target, _spy)


_READ_STEPS = (
    "decoy.cli.run._prepare.check_before_read",
    "decoy.cli.run._prepare.run_pre_scan",
    "decoy.cli.run._prepare._load_sources_from_config",
    "decoy.cli.run._prepare.check_before_run",
    "decoy_engine.run_pipeline",
)


def _doc(result: Result) -> dict[str, Any]:
    return json.loads(result.stdout)


# AT-1 / AT-2: the refusal itself


def test_at1_default_run_absent_companion_refuses_before_any_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    config = _hash_eligible_config(tmp_path)
    out_dir = tmp_path / "D"
    calls = _Calls()
    for target in _READ_STEPS:
        calls.watch(monkeypatch, target)
    result = runner.invoke(app, ["run", str(config), "--json", "--out-dir", str(out_dir)])
    assert result.exit_code == EXIT_INPUT, result.output
    doc = _doc(result)
    assert doc["code"] == "native_required_absent"
    assert doc["error_kind"] == "native"
    assert "--no-native" in doc["error"]
    assert "decoy explain native" in doc["error"]
    assert calls.names == []
    assert not (tmp_path / "out.csv").exists()
    assert not out_dir.exists() or list(out_dir.iterdir()) == []


def test_at2_broken_companion_refuses_with_reason_and_no_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _stub_probe(monkeypatch, _status(ok=False))
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    doc = _doc(result)
    assert doc["code"] == "native_required_abi_mismatch"
    assert "not usable" in doc["error"]
    assert "abi_mismatch" in doc["error"]
    assert SENTINEL not in result.stdout
    assert SENTINEL not in result.stderr
    assert not (tmp_path / "out.csv").exists()


# AT-3 / AT-4 / AT-12: the intents that must not get the new refusal


def test_at3_no_native_runs_on_python_when_companion_absent(
    tmp_path: Path, force_absent_companion: None
):
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    assert _doc(result)["native_route"]["label"] == "pandas (legacy adapter)"
    assert "native_required_" not in result.output
    assert (tmp_path / "out.csv").exists()


def test_at4_native_flag_keeps_its_own_code(tmp_path: Path, force_absent_companion: None):
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--native", "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert _doc(result)["code"] == "native_require_absent"


def test_at12_flag_conflict_wins_over_the_companion_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    seen: list[str] = []

    def _never(**_: object) -> None:
        seen.append("called")

    monkeypatch.setattr("decoy._native_gate.require_companion", _never)
    config = _hash_eligible_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--native", "--no-native", "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert _doc(result)["code"] == "native_flag_conflict"
    assert seen == []


# AT-5: a healthy companion changes nothing


def test_at5_healthy_companion_does_not_raise():
    _native_gate.require_companion(intent="default", opt_out="--no-native", status=_status(ok=True))


def test_at5_healthy_companion_run_matches_the_waived_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    # The real check first: a healthy stub lets the run through. The engine still sees no
    # companion, so the route is the one a waived run takes on this host.
    _stub_probe(monkeypatch, _status(ok=True))
    first = tmp_path / "real"
    first.mkdir()
    real = runner.invoke(app, ["run", str(_hash_eligible_config(first)), "--json"])
    assert real.exit_code == 0, real.output

    # Control: the same run with the requirement waived (main's behavior).
    second = tmp_path / "waived"
    second.mkdir()
    monkeypatch.setattr("decoy._native_gate.require_companion", lambda **_: None)
    waived = runner.invoke(app, ["run", str(_hash_eligible_config(second)), "--json"])
    assert waived.exit_code == 0, waived.output

    assert _doc(real)["native_route"]["label"] == _doc(waived)["native_route"]["label"]
    assert (first / "out.csv").read_bytes() == (second / "out.csv").read_bytes()


# AT-6: DuckDB staging comes after the refusal


def test_at6_duckdb_source_refuses_before_acquiring_a_relation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    pytest.importorskip("duckdb")
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = _duckdb_config(tmp_path, {})
    calls = _Calls()
    calls.watch(monkeypatch, "decoy.cli.run._prepare.acquire_relation")
    prefixes: list[str | None] = []
    real_mkdtemp = __import__("tempfile").mkdtemp

    def _mkdtemp(*args: object, **kwargs: object) -> str:
        prefixes.append(kwargs.get("prefix"))
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr("tempfile.mkdtemp", _mkdtemp)
    result = runner.invoke(app, ["run", str(config), "--json", "--duckdb-source", f"people={db}"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert _doc(result)["code"] == "native_required_absent"
    assert calls.names == []
    assert "decoy-duckdb-" not in prefixes


# AT-7: decoy.mask()


def test_at7_mask_default_refuses_before_staging_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    cfg = yaml.safe_load(_hash_eligible_config(tmp_path).read_text())
    frame = pd.DataFrame({"id": ["a", "b"], "email": ["a@x.com", "b@x.com"]})
    calls = _Calls()
    calls.watch(monkeypatch, "decoy.api._stage_data_sources")
    with pytest.raises(_native_gate.NativeGateError) as exc_info:
        decoy.mask(config=cfg, data=frame)
    assert exc_info.value.code == "native_required_absent"
    assert "native=False" in str(exc_info.value)
    assert "--no-native" not in str(exc_info.value)
    assert calls.names == []

    assert isinstance(decoy.mask(config=cfg, data=frame, native=False), pd.DataFrame)


# AT-8: every shape of a real run


def test_at8_chunked_default_run_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    config = _hash_eligible_config(tmp_path)
    calls = _Calls()
    calls.watch(monkeypatch, "decoy.cli.run._execute.lazy_sources")
    result = runner.invoke(app, ["run", str(config), "--chunked", "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert _doc(result)["code"] == "native_required_absent"
    assert calls.names == []


def test_at8_generate_only_default_run_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
):
    config = _generate_only_config(tmp_path)
    calls = _Calls()
    calls.watch(monkeypatch, "decoy_engine.run_pipeline")
    result = runner.invoke(app, ["run", str(config), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert _doc(result)["code"] == "native_required_absent"
    assert calls.names == []
    assert not (tmp_path / "gen.csv").exists()


# AT-9: preview is exempt


def test_at9_rows_preview_is_exempt(tmp_path: Path, force_absent_companion: None):
    config = _generate_only_config(tmp_path)
    result = runner.invoke(app, ["run", str(config), "--rows", "5"])
    assert result.exit_code == 0, result.output
    assert "native_required_" not in result.output
    assert "employee_id" in result.output


# AT-11: unit contract of require_companion


@pytest.mark.parametrize("intent", ["require", "disable"])
def test_at11_other_intents_return_without_probing(
    intent: NativeIntent, monkeypatch: pytest.MonkeyPatch
):
    probes: list[int] = []
    monkeypatch.setattr("decoy._native_gate._probe_status", lambda: probes.append(1))
    _native_gate.require_companion(intent=intent, opt_out="--no-native")
    _native_gate.require_companion(intent=intent, opt_out="--no-native", status=_status(ok=False))
    assert probes == []


def test_at11_default_without_status_probes_exactly_once(monkeypatch: pytest.MonkeyPatch):
    probes: list[int] = []

    def _probe() -> NativeCompanionStatus:
        probes.append(1)
        return _status(ok=True)

    monkeypatch.setattr("decoy._native_gate._probe_status", _probe)
    _native_gate.require_companion(intent="default", opt_out="--no-native")
    assert probes == [1]


def test_at11_default_with_broken_status_raises_with_reason_token():
    with pytest.raises(_native_gate.NativeGateError) as exc_info:
        _native_gate.require_companion(
            intent="default", opt_out="--no-native", status=_status(ok=False)
        )
    assert exc_info.value.code == "native_required_abi_mismatch"
    assert SENTINEL not in str(exc_info.value)
    assert "Reinstall" in str(exc_info.value)


# AT-13: `run --all` forwards --no-native to every child


@pytest.fixture
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    return folder


def test_at13_run_all_forwards_no_native_to_each_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _home: Path
):
    from tests.e2e.project_layout.test_run_all import _fake_project, _run_all, _spy

    root = _fake_project(tmp_path, ["a", "b"])
    spy = _spy(monkeypatch)
    result = _run_all(root, "--no-native")
    assert result.exit_code == 0, result.output
    assert len(spy.calls) == 2
    assert all("--no-native" in cmd for cmd in spy.calls)
    assert spy.codes == [0, 0]


@pytest.mark.skipif(
    _COMPANION_IMPORTS, reason="children are unpatched subprocesses: a real companion would run"
)
def test_at13_run_all_without_the_flag_refuses_in_each_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _home: Path
):
    from tests.e2e.project_layout.test_run_all import _fake_project, _run_all, _spy

    root = _fake_project(tmp_path, ["a", "b"])
    spy = _spy(monkeypatch)
    result = _run_all(root)
    assert result.exit_code != 0, result.output
    assert len(spy.calls) == 2
    assert not any("--no-native" in cmd for cmd in spy.calls)
    assert spy.codes == [EXIT_INPUT, EXIT_INPUT]
