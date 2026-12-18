"""KEY-ONE C3: the mask key is admitted before any source is touched, on every route.

Every source path is absent, so a source touch would give a source error instead of a key
refusal. The spies record the calls that read, stage or probe a source, and each one must stay
at zero while the key is refused. The two refusal codes are `keyed_strategy_requires_secret`
(no reference at all) and `missing_mask_secret` (a reference that names nothing readable).
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.run import _prepare
from tests.e2e.key_one._support import config_k, write_config

runner = CliRunner()

EXPORT_LINE = "export DECOY_MASK_SECRET=$(openssl rand -hex 32)"
UNSET_VAR = "DECOY_KEY_ONE_C3_NEVER_SET"
# The names `_prepare` calls to read, stage or probe a source. Each is patched in that namespace.
SPIED = (
    "acquire_relation",
    "check_declared_before_acquire",
    "check_static_before_acquire",
    "check_before_run",
    "check_before_read",
    "run_pre_scan",
    "_load_chunked_sources",
    "_load_sources_from_config",
)

NO_REF = "keyed_strategy_requires_secret"
MISSING = "missing_mask_secret"


def _parquet(cfg: dict[str, Any], absent: Path) -> None:
    cfg["sources"] = {"people": {"type": "file", "format": "parquet", "path": str(absent)}}


def _pre_scan(cfg: dict[str, Any], absent: Path) -> None:
    cfg["pre_scan"] = {"detectors": ["regex"]}


def _duckdb(cfg: dict[str, Any], absent: Path) -> None:
    cfg["sources"] = {}


# route id -> (edit to the config, extra argv)
ROUTES: dict[str, tuple[Callable[[dict[str, Any], Path], None], Callable[[Path], list[str]]]] = {
    "csv_plain": (lambda cfg, absent: None, lambda absent: []),
    "csv_chunked": (lambda cfg, absent: None, lambda absent: ["--chunked"]),
    "parquet": (_parquet, lambda absent: []),
    "pre_scan": (_pre_scan, lambda absent: []),
    "duckdb_source": (
        _duckdb,
        lambda absent: ["--duckdb-source", f"people={absent.with_suffix('.duckdb')}"],
    ),
}

# state id -> (secret_ref in the config, extra argv, expected code)
STATES: dict[str, tuple[str | None, list[str], str]] = {
    "no_ref": (None, [], NO_REF),
    "env_ref_unset": (f"env:{UNSET_VAR}", [], MISSING),
    "file_ref_no_file": ("file:/nonexistent/key-one-c3/secret.key", [], MISSING),
    "flag_env_unset": (None, ["--mask-secret", f"env:{UNSET_VAR}"], MISSING),
}


@pytest.fixture
def spy_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every spied source touch, by name. Each call goes on to the real function."""
    calls: list[str] = []
    for name in SPIED:
        real = getattr(_prepare, name)

        def spy(
            *args: object, _name: str = name, _real: Callable = real, **kwargs: object
        ) -> object:
            calls.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(_prepare, name, spy)
    real_mkdtemp = tempfile.mkdtemp

    def spy_mkdtemp(*args: object, **kwargs: object) -> str:
        calls.append("tempfile.mkdtemp")
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", spy_mkdtemp)
    return calls


@pytest.mark.parametrize("state", list(STATES))
@pytest.mark.parametrize("route", list(ROUTES))
def test_key_refusal_comes_before_any_source_touch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    spy_calls: list[str],
    route: str,
    state: str,
) -> None:
    secret_ref, state_argv, code = STATES[state]
    monkeypatch.delenv(UNSET_VAR, raising=False)
    monkeypatch.delenv("DECOY_MASK_SECRET", raising=False)
    absent = tmp_path / "absent" / "people.csv"
    out = tmp_path / "out.csv"
    cfg = config_k(absent, out, secret_ref=secret_ref)
    edit, route_argv = ROUTES[route]
    edit(cfg, absent)
    path = write_config(tmp_path / "k.yaml", cfg)

    result = runner.invoke(app, ["run", str(path), *route_argv(absent), *state_argv])

    text = " ".join((result.output + result.stderr).split())
    assert result.exit_code != 0, text
    assert code in text, text
    assert EXPORT_LINE in text, text
    assert spy_calls == []
    assert not out.exists()
    assert not absent.parent.exists()
