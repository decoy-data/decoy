"""PRE-RUN-CHECK: the check does not doubt what Decoy itself writes.

For each shipped mask template, and for what `decoy init` writes on sample files, the check names
no column that has a masking rule, unless a review note already marks that column.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.test_bundled_templates_e2e import _MASK_TEMPLATES, _materialize
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SAMPLES = sorted(
    [*(FIXTURES / "synthea_small").glob("*.csv"), *(FIXTURES / "qa_first_user").glob("*.csv")]
)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)


def _named(config_path: Path) -> list[str]:
    """Every column the check names, as `table.column strategy kinds`."""
    result = runner.invoke(app, ["validate", str(config_path), "--json"])
    assert result.exit_code == 0, result.output
    member = json.loads(result.stdout.strip().splitlines()[-1])["pre_scan"]
    assert member["status"] in ("passed", "warned"), member
    return [
        f"{f['table']}.{f['column']} {f['strategy']} {[k['detector_id'] for k in f['kinds']]}"
        for f in member["findings"]
    ]


def _doubted(config_path: Path) -> list[str]:
    """The columns with a masking rule among them."""
    return [n for n in _named(config_path) if n.split(" ")[1] not in ("None", "passthrough")]


# `gdpr` shuffles `salary`. Five-digit salaries look like ZIP codes, and a shuffle keeps every
# value, so the check names that column, and only that one.
_KNOWN = {"gdpr": ["users.salary shuffle ['us_zip']"]}


@pytest.mark.parametrize("name", _MASK_TEMPLATES)
def test_a_shipped_template_is_not_doubted(name: str, tmp_path: Path) -> None:
    config_path, _, _ = _materialize(name, tmp_path)
    assert _named(config_path) == _KNOWN.get(name, [])


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_what_init_writes_is_not_doubted(sample: Path, tmp_path: Path) -> None:
    source = tmp_path / sample.name
    shutil.copy(sample, source)
    out = tmp_path / "pipeline.yaml"
    made = runner.invoke(app, ["init", str(source), "--has-header", "--output", str(out)])
    assert made.exit_code == 0, made.output
    assert _doubted(out) == [], out.read_text(encoding="utf-8")


def test_the_demo_pipeline_is_not_doubted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    made = runner.invoke(app, ["demo", "--out-dir", str(tmp_path / "demo")])
    assert made.exit_code == 0, made.output
    assert _doubted(tmp_path / "demo" / "pipeline.yaml") == []
