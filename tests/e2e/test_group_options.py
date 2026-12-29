"""An option of a column group counts on whichever column of the group it is written."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

_MEMBERS = ("first_name", "last_name", "email")


def _config(folder: Path, first: dict[str, Any], email: dict[str, Any]) -> None:
    (folder / "in.csv").write_text(
        "first_name,last_name,email\nAnn,Lee,ann@example.invalid\n", "utf-8"
    )
    written = {"first_name": first, "email": email}
    columns = [
        {
            "name": name,
            "strategy": "faker",
            "provider": "composite_name_email",
            "coherent_with": [other for other in _MEMBERS if other != name],
            **written.get(name, {}),
        }
        for name in _MEMBERS
    ]
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {"t": {"type": "file", "format": "csv", "path": "in.csv", "has_header": True}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), "utf-8")


def _pool(domain: str) -> dict[str, Any]:
    return {"provider_config": {"domain_pool": [domain]}}


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "a" * 64)


def test_an_option_on_a_later_column_counts(tmp_path: Path) -> None:
    _config(tmp_path, {}, _pool("corp.test"))
    result = CliRunner().invoke(app, ["run", "p.yaml"])
    assert result.exit_code == 0, result.output
    [written] = list(tmp_path.rglob("t.csv"))
    with written.open(encoding="utf-8", newline="") as handle:
        (row,) = csv.DictReader(handle)
    assert row["email"].endswith("@corp.test")


@pytest.mark.parametrize("command", ["validate", "run"])
def test_two_values_for_one_option_are_refused(command: str, tmp_path: Path) -> None:
    _config(tmp_path, _pool("one.test"), _pool("two.test"))
    result = CliRunner().invoke(app, [command, "p.yaml"])
    assert result.exit_code == 1, result.output
    assert "Composite wiring inconsistent" in result.output
    assert list(tmp_path.rglob("t.csv")) == []
