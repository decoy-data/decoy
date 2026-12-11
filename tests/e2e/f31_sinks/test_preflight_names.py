"""AC1d round 2: a credential URL in a name position never reaches a check, a location or a loader error.

Each case plants a URL with a user and a password where the config or the program puts a word of
its own: the connector in a `.decoy` file, and a `sources` key. The password must be absent from
the human report and from `--json`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from tests.csv_sources import csv_source

PW = "DECOY_CANARY_F31_4W8D"
URL = f"https://user:{PW}@example.com/data"
runner = CliRunner()


def _both(argv: list[str]) -> tuple[Result, Result]:
    return (
        runner.invoke(app, [*argv, "--json"]),
        runner.invoke(app, argv),
    )


def _config(tmp_path: Path, source_key: str, source: dict[str, object] | None = None) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {source_key: source if source is not None else csv_source(src)},
        "tables": [{"name": "customers", "columns": [{"name": "email", "strategy": "redact"}]}],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def test_an_unknown_connector_word_in_a_program_is_withheld(tmp_path: Path) -> None:
    program = tmp_path / "p.decoy"
    program.write_text(
        "decoy 1\npipeline nightly {\n  seed 42\n"
        f'  mask customers from \'{URL}\'("in.csv") to csv("out.csv") {{\n'
        "    email : redact\n  }\n}\n",
        encoding="utf-8",
    )
    as_json, human = _both(["validate", "preflight", str(program)])
    assert as_json.exit_code != 0
    for result in (as_json, human):
        assert PW not in result.output
        assert "lang.unknown_connector" in result.output or "unknown_connector" in result.output
    assert "<withheld>" in as_json.output


def test_a_source_key_with_credentials_is_withheld_in_names_and_locations(
    tmp_path: Path,
) -> None:
    config = _config(
        tmp_path, URL, {"type": "file", "path": "missing.csv", "format": "csv", "has_header": True}
    )
    as_json, human = _both(["validate", "preflight", str(config)])
    for result in (as_json, human):
        assert PW not in result.output
    doc = json.loads(as_json.output)
    rows = [c for c in doc["checks"] if c["name"].startswith("source.")]
    assert rows and all(c["name"].startswith("source.<withheld>.") for c in rows)
    assert all(c["location"].startswith("sources.<withheld>.") for c in rows)


def test_a_remote_source_key_with_credentials_is_withheld_in_the_gate(tmp_path: Path) -> None:
    config = _config(tmp_path, URL, {"type": "s3", "bucket": "b", "key": "k", "format": "csv"})
    as_json, human = _both(["validate", str(config)])
    for result in (as_json, human):
        assert PW not in result.output


@pytest.mark.parametrize("verdict", ["UNKNOWN"])
def test_an_unknown_capacity_does_not_blame_the_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    import decoy_engine.execution as engine_execution
    from decoy_engine import CapacityEstimate, CapacityVerdict

    estimate = CapacityEstimate(
        verdict=getattr(CapacityVerdict, verdict),
        code=None,
        needed_bytes=None,
        available_bytes=None,
        route="full_frame",
        message=f"{URL}",
    )
    monkeypatch.setattr(engine_execution, "estimate_job_capacity", lambda *_a, **_k: estimate)
    config = _config(tmp_path, "customers")
    as_json, human = _both(["validate", "preflight", str(config)])
    for result in (as_json, human):
        assert PW not in result.output
        assert "route is not confirmed" not in result.output
    assert "not checked -- Capacity could not be determined for this job." in " ".join(
        human.output.split()
    )
