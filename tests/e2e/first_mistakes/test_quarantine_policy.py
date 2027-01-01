"""`error_policy: quarantine` is refused before any read, with what to write instead."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.first_mistakes._jobs import DATA_MARKER, both, job, messages, redact

runner = CliRunner()
ROOT = Path(__file__).resolve().parents[3]
CODE = "protected_quarantine_unavailable"
MESSAGE = (
    "`error_policy: quarantine` in table 't', column 'age': setting rows aside for values that "
    "do not fit the declared type is not available yet. Use `error_policy: fail` to stop the run "
    'at such a value and write nothing, or `error_policy: "null"` to write an empty cell in its '
    "place."
)
BLOCK = {
    "schema_version": 1,
    "access_policy": "ops",
    "retention_seconds": 3600,
    "max_rows": 10,
    "max_bytes": 100000,
    "required_protection": "encrypted_local",
}


def _job(policy: str, **top: object) -> dict[str, Any]:
    age = {
        "name": "age",
        "strategy": "passthrough",
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1"},
        "error_policy": policy,
    }
    return job([redact("email"), age], **top)


DATA = f"email,age\n{DATA_MARKER},41\n{DATA_MARKER},old\n"


@pytest.mark.parametrize("top", ({}, {"protected_quarantine": BLOCK}), ids=("bare", "with block"))
def test_validate_and_run_refuse_it_alike(
    top: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    found = both(tmp_path, monkeypatch, caplog, _job("quarantine", **top), data=DATA)
    assert messages(found) == [MESSAGE]
    assert (found["validate exit"], found["run exit"]) == ("1", "1")
    run = json.loads(found["run json"])
    assert run["code"] == CODE and MESSAGE in run["error"]
    assert not list(tmp_path.glob("**/out.csv"))
    plan = runner.invoke(
        app, ["run", str(tmp_path / "job.yaml"), "--explain-plan", "--no-native", "--json"]
    )
    assert (plan.exit_code, json.loads(plan.stdout)["code"]) == (1, CODE)


def test_nothing_is_read_before_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = _job("quarantine")
    config["sources"]["t"]["path"] = "not_there.csv"
    found = both(tmp_path, monkeypatch, caplog, config)
    assert json.loads(found["run json"])["code"] == CODE


@pytest.mark.parametrize(
    ("shown", "exit_code", "ages"),
    (("error_policy: fail", "3", None), ('error_policy: "null"', "0", ["41", ""])),
)
def test_each_replacement_the_message_shows_does_what_it_says(
    shown: str,
    exit_code: str,
    ages: list[str] | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert f"`{shown}`" in MESSAGE
    policy = shown.split(": ")[1].strip('"')
    found = both(tmp_path, monkeypatch, caplog, _job(policy), data=DATA)
    assert found["run exit"] == exit_code, found["run text"]
    outputs = list(tmp_path.glob("**/out.csv"))
    if ages is None:
        assert outputs == []
    else:
        rows = outputs[0].read_text(encoding="utf-8").splitlines()[1:]
        assert [row.split(",")[1].strip('"') for row in rows] == ages


def test_the_row_quarantine_block_still_sets_rows_aside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    when = {
        "name": "when",
        "strategy": "date_shift",
        "namespace": "n",
        "provider_config": {"date_format": "%Y-%m-%d"},
    }
    block = {"enabled": True, "output_path": "bad.csv", "triggers": ["format_error"]}
    found = both(
        tmp_path,
        monkeypatch,
        caplog,
        job([when], quarantine=block),
        data=f"when\n2020-01-01\n{DATA_MARKER}\n",
    )
    assert found["run exit"] == "0", found["run text"]
    assert list(tmp_path.glob("**/bad*"))


def test_explain_has_a_topic_for_the_code() -> None:
    result = runner.invoke(app, ["explain", CODE, "--json"])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)["body"]
    for shown in ("error_policy: fail", 'error_policy: "null"', "`quarantine:` block"):
        assert shown in body


def test_nothing_the_cli_ships_writes_or_promises_the_setting() -> None:
    setting = re.compile(r"error_policy\W{1,4}quarantine|protected_quarantine\s*[:=]")
    folders = ("src/decoy", "examples", "docs/guides")
    found = [
        f"{path.relative_to(ROOT)}"
        for folder in folders
        for path in sorted((ROOT / folder).rglob("*"))
        if path.suffix in {".py", ".yaml", ".yml", ".decoy", ".md"}
        and path.name not in ("_early_schema.py", "explain.py")
        and any(
            setting.search(line) and "not available yet" not in line
            for line in path.read_text(encoding="utf-8").splitlines()
        )
    ]
    assert found == []
    assert "stores the row" not in (ROOT / "docs/guides/decoy-language/06-from-yaml.md").read_text(
        encoding="utf-8"
    )
