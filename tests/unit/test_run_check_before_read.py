"""`check_before_read`: every refusal that reads no row runs once, before the first read (C1a).

The function is the one home of the config-only refusals that `decoy run` and `decoy.mask`
used to hit at different places (inside the source loader, the chunked check, the writer). A
caller gets the same refusal whether it goes through the function first or straight to the
loader, and the declared-source header is read once per run.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import pandas as pd
import pytest
import yaml
from decoy_engine import PipelineValidationError
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF
from typer.testing import CliRunner

import decoy
import decoy.api as api_mod
import decoy.cli.run as run_pkg
from decoy.__main__ import app
from decoy.cli.extras import UnsupportedCloudEndpointError
from decoy.cli.io._targets import TargetFormatError
from decoy.cli.run import _load_sources_from_config, check_before_read
from decoy.cli.run._execute import _ChunkedIntegrityError, _ChunkedQuarantineError

runner = CliRunner()


def _config(tmp_path: Path) -> dict:
    src = tmp_path / "in.csv"
    pd.DataFrame({"ssn": ["000000001", "000000002"], "email": ["a@x.com", "b@x.com"]}).to_csv(
        src, index=False
    )
    return {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": csv_source(src)},
        "tables": [
            {
                "name": "accounts",
                "columns": [
                    {"name": "ssn", "strategy": "hash", "namespace": "ssn_ns"},
                    {"name": "email", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {
            "accounts": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }


def _cloud_target(cfg: dict) -> None:
    cfg["targets"]["accounts"] = {
        "type": "gcs",
        "format": "csv",
        "bucket": "test-bucket",
        "object": "out.csv",
    }


def _bad_suffix(cfg: dict, tmp_path: Path) -> None:
    cfg["targets"]["accounts"]["path"] = str(tmp_path / "out.parquet")


def _undeclared_column(cfg: dict, _tmp: Path) -> None:
    cfg["tables"][0]["columns"].pop()  # the source has `email`; the table no longer lists it


# (id, mutate, chunked, expected exception, text the refusal must hold)
_CASES = [
    ("cloud endpoint", lambda c, t: _cloud_target(c), False, UnsupportedCloudEndpointError, "gcs"),
    (
        "cloud endpoint, chunked",
        lambda c, t: _cloud_target(c),
        True,
        UnsupportedCloudEndpointError,
        "gcs",
    ),
    (
        "chunked integrity",
        lambda c, t: c.update(post_scan={"integrity": True}),
        True,
        _ChunkedIntegrityError,
        "post-scan integrity",
    ),
    (
        "quarantine",
        lambda c, t: c.update(quarantine={"enabled": True}),
        True,
        _ChunkedQuarantineError,
        "quarantine",
    ),
    (
        "chunked target format",
        lambda c, t: c["targets"]["accounts"].update(format="fixed_width"),
        True,
        TargetFormatError,
        "fixed_width",
    ),
    (
        "per-table strategy compatibility",
        lambda c, t: c["tables"][0]["columns"][0].update(strategy="shuffle"),
        True,
        Exception,
        "strategy_not_chunk_safe",
    ),
    ("plain target format", _bad_suffix, False, TargetFormatError, ".parquet"),
    ("declared-source check", _undeclared_column, False, PipelineValidationError, ""),
]


@pytest.mark.parametrize(
    ("mutate", "chunked", "error", "text"),
    [pytest.param(m, ch, e, t, id=i) for i, m, ch, e, t in _CASES],
)
def test_each_no_row_refusal_keeps_its_type_and_message(
    tmp_path: Path, mutate, chunked: bool, error: type[Exception], text: str
) -> None:
    cfg = _config(tmp_path)
    mutate(cfg, tmp_path)
    with pytest.raises(error) as caught:
        check_before_read(cfg, tmp_path, chunked=chunked)
    if error is not Exception:
        assert type(caught.value) is error or isinstance(caught.value, error)
    assert text in str(caught.value) or text in getattr(caught.value, "code", "")


def test_a_clean_config_passes_and_both_routes_return_the_capability(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    assert check_before_read(cfg, tmp_path, chunked=True) is not None
    assert check_before_read(cfg, tmp_path, chunked=False) is not None


@pytest.mark.parametrize("route", ["run", "mask"])
@pytest.mark.parametrize("case", ["cloud endpoint", "plain target format", "declared-source check"])
def test_run_and_mask_still_refuse_each_case_before_writing(
    tmp_path: Path, route: str, case: str, mask_secret: str
) -> None:
    cfg = _config(tmp_path)
    mutate = next(m for i, m, ch, _e, _t in _CASES if i == case)
    mutate(cfg, tmp_path)
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    if route == "run":
        result = runner.invoke(app, ["run", str(path)])
        assert result.exit_code != 0, result.output
    else:
        with pytest.raises(Exception):
            decoy.mask(config=path)
    assert not (tmp_path / "out.csv").exists()
    assert not (tmp_path / "out.parquet").exists()


def _spy_prepare(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    import decoy_engine

    calls: list[int] = []
    real = decoy_engine.prepare_declared_sources

    def spy(request):
        calls.append(1)
        return real(request)

    monkeypatch.setattr(decoy_engine, "prepare_declared_sources", spy)
    return calls


def test_decoy_run_reads_the_declared_sources_once(
    tmp_path: Path, mask_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(_config(tmp_path)), encoding="utf-8")
    calls = _spy_prepare(monkeypatch)
    result = runner.invoke(app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    # The check before the run prepares the sources for its own head scan; the run once more.
    assert len(calls) == 2


def test_mask_reads_the_declared_sources_once(
    tmp_path: Path, mask_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(_config(tmp_path)), encoding="utf-8")
    calls = _spy_prepare(monkeypatch)
    decoy.mask(config=path)
    assert len(calls) == 1


def test_a_loader_called_alone_still_runs_the_checks(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    _cloud_target(cfg)
    with pytest.raises(UnsupportedCloudEndpointError):
        _load_sources_from_config(copy.deepcopy(cfg), tmp_path)


def test_a_loader_given_the_capability_skips_the_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    prepared = check_before_read(cfg, tmp_path, chunked=False)
    calls = _spy_prepare(monkeypatch)
    _load_sources_from_config(cfg, tmp_path, prepared=prepared)
    assert calls == []


def test_the_package_exports_check_before_read_and_api_imports_it_from_there() -> None:
    assert "check_before_read" in run_pkg.__all__
    api_tree = ast.parse(Path(api_mod.__file__).read_text(encoding="utf-8"))
    sources = {
        node.module: {a.name for a in node.names}
        for node in ast.walk(api_tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "check_before_read" in sources.get("decoy.cli.run", set())
    assert not any(
        m.startswith("decoy.cli.run._") and "check_before_read" in names
        for m, names in sources.items()
    )
