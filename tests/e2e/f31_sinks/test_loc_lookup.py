"""AC1d round 4: the CI line comes from the raw key, and the raw key is never printed.

A target named `sales orders` is a valid key that the display rule withholds. The finding keeps
its original segments privately, so `decoy ci check` still puts the annotation on the key's line.
A target keyed by a credential URL with a dotted password reaches every CI output as `<withheld>`.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from decoy._display import Loc
from decoy._safe_messages import legacy_text
from decoy.cli.gate import GateFinding, finding_message
from tests.ci_support import MANIFEST_NAME, ci_check, ci_manifest, make_repo, parse_stdout, write

PW = "DECOY_CANARY_F31_8H2K"
URL = f"https://user:prefix.{PW}.suffix@example.org/data"


def _pipeline(target_key: str) -> str:
    doc = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {
            target_key: {"type": "file", "path": "data/in.csv", "format": "csv", "has_header": True}
        },
        "tables": [{"name": target_key, "columns": [{"name": "email", "strategy": "redact"}]}],
        "targets": {target_key: {"type": "file", "format": "csv", "path": "out/out.parquet"}},
    }
    return yaml.safe_dump(doc, sort_keys=False)


def _repo(tmp_path: Path, key: str) -> Path:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, ci_manifest(pipelines="  - id: primary\n    path: pipeline.yaml\n"))
    write(repo, "pipeline.yaml", _pipeline(key))
    return repo


def test_a_key_with_a_space_keeps_its_ci_line(tmp_path: Path) -> None:
    text = _pipeline("sales orders")
    rows = text.splitlines()
    line = next(n for n in range(rows.index("targets:"), len(rows)) if "format: csv" in rows[n]) + 1
    report = parse_stdout(ci_check(_repo(tmp_path, "sales orders"), "--format", "json"))
    found = [f for f in report["findings"] if f["rule_id"].startswith("validate.")]
    assert found, report
    assert any(f["location"] and f["location"]["start_line"] == line for f in found), found
    assert "sales orders" not in json.dumps(report)


def test_a_credential_key_reaches_no_ci_output(tmp_path: Path) -> None:
    repo = _repo(tmp_path, URL)
    for fmt in ("json", "sarif"):
        result = ci_check(repo, "--format", fmt)
        assert PW not in result.stdout + result.stderr


def test_a_finding_with_a_canary_in_its_lookup_path_prints_no_canary() -> None:
    finding = GateFinding(
        "config", "error", "c", legacy_text("m"), location=Loc.of("targets", URL, "format")
    )
    shapes = [
        repr(finding),
        str(finding.location),
        finding.text,
        json.dumps(finding_message(finding)),
        json.dumps(finding_message(finding, config_only=True)),
    ]
    assert all(PW not in s for s in shapes)
    assert finding.lookup_text is not None and PW in finding.lookup_text  # held, not printed
