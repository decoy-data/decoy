"""CLI-SPLIT S2: `decoy.cli.preflight` became a package and keeps what the old module exported."""

from __future__ import annotations

import importlib
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

# Every non-underscore name the single-file `decoy/cli/preflight.py` bound at a3c1fc31 (it had no
# `__all__`, so a wildcard import yielded all of them). Taken with an AST walk of that file.
_PREFLIGHT_BASE_NAMES = frozenset(
    {
        "Any",
        "CAPACITY_CHECK",
        "ConfigFileError",
        "EXIT_CAPACITY",
        "EXIT_USAGE",
        "EXIT_WARNINGS",
        "OutputMode",
        "PLAN_UNCOMPILABLE_CHECK",
        "PREFLIGHT_EPILOG",
        "Path",
        "Text",
        "annotations",
        "capacity_codes",
        "code",
        "config_refusal",
        "dataclass",
        "emit_json",
        "error",
        "exit_code_for",
        "field",
        "hint",
        "load_config_mapping",
        "pipeline_argument",
        "preflight",
        "resolve_pipeline",
        "setup_output",
        "success",
        "typer",
        "warn",
    }
)

# The private names the repo imports by name (`gate/_layers.py`, tests).
_PRIVATE_NAMES = (
    "_PreflightAccumulator",
    "_check_source_files",
    "_check_target_overwrite",
    "_check_capacity",
    "_check_native",
)

_CHECKS = ("_check_source_files", "_check_target_overwrite", "_check_capacity", "_check_native")


def _package() -> object:
    return importlib.import_module("decoy.cli.preflight")


def test_preflight_wildcard_import_yields_the_names_of_the_old_module() -> None:
    namespace: dict[str, object] = {}
    exec("from decoy.cli.preflight import *", namespace)
    assert {n for n in namespace if not n.startswith("_") and n != "__builtins__"} == (
        _PREFLIGHT_BASE_NAMES
    )


@pytest.mark.parametrize("name", sorted(_PREFLIGHT_BASE_NAMES))
def test_preflight_named_import_still_works(name: str) -> None:
    assert hasattr(_package(), name)


@pytest.mark.parametrize("name", _PRIVATE_NAMES)
def test_preflight_private_names_the_repo_imports_are_still_bound(name: str) -> None:
    assert hasattr(_package(), name)


def test_preflight_package_defines_no_all() -> None:
    assert not hasattr(_package(), "__all__")


def test_validate_uses_the_preflight_command_and_epilog_of_the_package() -> None:
    package = _package()
    validate = importlib.import_module("decoy.cli.validate")
    assert validate.PREFLIGHT_EPILOG is package.PREFLIGHT_EPILOG  # type: ignore[attr-defined]
    assert validate._preflight_command is package.preflight  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Patch reach: a patch of a check on the package is seen by the command AND the gate.
# ---------------------------------------------------------------------------


def _clean_config(tmp_path: Path) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com", "c@d.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "cust_ns",
                    }
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _spy_on_the_checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    package = _package()
    seen: list[str] = []

    def spy(name: str, real):  # type: ignore[no-untyped-def]
        def wrapper(*args, **kwargs):  # type: ignore[no-untyped-def]
            seen.append(name)
            return real(*args, **kwargs)

        return wrapper

    for name in _CHECKS:
        monkeypatch.setattr(package, name, spy(name, getattr(package, name)))
    return seen


@pytest.mark.parametrize("route", [["validate", "preflight"], ["validate"]])
def test_a_patch_of_the_checks_on_the_package_is_seen_by_both_routes(
    route: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy_on_the_checks(monkeypatch)
    result = CliRunner().invoke(app, [*route, str(_clean_config(tmp_path))])
    assert result.exit_code == 0, result.output
    # Each check runs once on this route. The gate does not call the target check from the
    # preflight layer (it runs it in its own layer), so that name is asserted for the command only.
    expected = {"_check_source_files", "_check_capacity", "_check_native"}
    if route == ["validate", "preflight"]:
        expected |= {"_check_target_overwrite"}
    assert expected <= set(seen), seen
    for name in expected:
        assert seen.count(name) == 1, (name, seen)
