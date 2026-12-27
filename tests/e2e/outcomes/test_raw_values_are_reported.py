"""Issue 58: the post-scan warns about raw values that were passed through."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


def _ssns() -> list[str]:
    """Made up, in the ranges that a real number can have: no detector reads 900 and up as one."""
    rng = random.Random(58)
    return [f"{100 + n % 560}-{n % 89 + 10}-{n:04d}" for n in rng.sample(range(1000, 9999), 300)]


def _emails() -> list[str]:
    rng = random.Random(59)
    return [f"zq.person{n}@example.com" for n in rng.sample(range(10000, 99999), 300)]


COLUMNS = {"ssn": _ssns, "email": _emails}


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "5e" * 32)


def _pipeline(name: str, column: str, rule: dict[str, str]) -> str:
    cfg = {
        "version": 2,
        "global_settings": {"mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {
            "people": {"type": "file", "format": "csv", "has_header": True, "path": "./people.csv"}
        },
        "tables": [{"name": "people", "columns": [{"name": column, **rule}]}],
        "targets": {"people": {"type": "file", "format": "csv", "path": f"./{name}.csv"}},
        "post_scan": {"integrity": True},
    }
    Path(f"{name}.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    return f"{name}.yaml"


def _strings_under_messages(node: object, under: bool = False) -> list[str]:
    """Every string the report keeps under a key that names a message or a warning."""
    if isinstance(node, str):
        return [node] if under else []
    if isinstance(node, dict):
        pairs = [(v, under or "message" in k or "warning" in k) for k, v in node.items()]
    elif isinstance(node, list):
        pairs = [(v, under) for v in node]
    else:
        return []
    return [s for value, flag in pairs for s in _strings_under_messages(value, flag)]


def _warnings(pipeline: str) -> tuple[int, int, str]:
    """Warnings in the summary and in --json, and all the text the user is shown."""
    plain = runner.invoke(app, ["run", pipeline])
    assert plain.exit_code == 0, plain.output
    line = re.search(r"Post-scan:.*?(\d+) warnings?", plain.stdout)
    assert line, f"the summary has no post-scan line: {plain.stdout}"
    machine = runner.invoke(app, ["run", pipeline, "--json"])
    assert machine.exit_code == 0, machine.output
    doc = json.loads(machine.stdout)
    in_json = len(doc["warnings"]) + doc["post_scan"]["counts"]["warning"]
    report = json.loads(Path(doc["post_scan"]["report"]).read_text())
    shown = [plain.stdout, plain.stderr, machine.stdout, machine.stderr]
    shown += _strings_under_messages(report)
    return int(line.group(1)), in_json, "\n".join(shown)


@pytest.mark.parametrize("column", COLUMNS)
def test_passed_through_raw_values_add_a_warning(column: str):
    """Passing raw values through shows at least one more warning than hashing them."""
    Path("people.csv").write_text("\n".join([column, *COLUMNS[column]()]) + "\n")
    raw = _warnings(_pipeline("raw", column, {"strategy": "passthrough"}))
    hashed = _warnings(_pipeline("hashed", column, {"strategy": "hash", "namespace": "n"}))
    assert raw[0] > hashed[0] and raw[1] > hashed[1], (
        f"summary {raw[0]} against {hashed[0]} hashed, --json {raw[1]} against {hashed[1]} hashed"
    )


@pytest.mark.parametrize("column", COLUMNS)
def test_no_source_value_is_printed(column: str):
    """stdout, stderr and the report's messages hold no source value."""
    values = COLUMNS[column]()
    Path("people.csv").write_text("\n".join([column, *values]) + "\n")
    text = _warnings(_pipeline("raw", column, {"strategy": "passthrough"}))[2]
    printed = sum(value in text for value in values)
    assert printed == 0, f"{printed} source values were printed"
