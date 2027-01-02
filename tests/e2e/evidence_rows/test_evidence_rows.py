"""Each strategy entry says whether its rule has a condition, and every report shows it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.ui.strategy_entries import CONFIGURED_RULES, strategy_words
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

MARKER = "ZZCONDITION"
runner = CliRunner()


def _column(name: str, strategy: str, **more: object) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **more}


def _job(tmp_path: Path) -> Path:
    columns = [
        _column("id", "passthrough"),
        _column("all", "redact"),
        _column("some", "redact", when=f"id != '{MARKER}'"),
        _column("short", "truncate", provider_config={"length": 9}),
    ]
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    (tmp_path / "in.csv").write_text("id,all,some,short\n1,a,b,c\n", encoding="utf-8")
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    out = tmp_path / "ev.json"
    result = runner.invoke(
        app,
        ["run", str(_job(tmp_path)), "--no-native", "--evidence-out", str(out), "--json"],
    )
    assert result.exit_code == 0, result.output
    return out, result.stdout


def _reports(tmp_path: Path, evidence: Path) -> dict[str, str]:
    shown = runner.invoke(app, ["report", "show", str(evidence)])
    assert shown.exit_code == 0, shown.output
    found = {"card": shown.output}
    for name, suffix in (("markdown", "md"), ("html", "html")):
        target = tmp_path / f"report.{suffix}"
        made = runner.invoke(
            app, ["report", "render", str(evidence), "--format", name, "-o", str(target)]
        )
        assert made.exit_code == 0, made.output
        found[suffix] = target.read_text(encoding="utf-8")
    return {name: " ".join(text.split()) for name, text in found.items()}


CONDITIONAL = "redact, only in rows that meet its condition"


def test_the_evidence_says_which_rules_have_a_condition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence, output = _evidence(tmp_path, monkeypatch)
    manifest = json.loads(evidence.read_text(encoding="utf-8"))
    assert {s["column"]: s["conditional"] for s in manifest["strategies"]} == {
        "id": False,
        "all": False,
        "some": True,
        "short": False,
    }
    # The library takes the same record: a refused key would be a warning of the run.
    assert "evidence" in json.loads(output)["library"]
    assert MARKER not in evidence.read_text(encoding="utf-8")
    for name, text in _reports(tmp_path, evidence).items():
        assert CONDITIONAL in text, name
        assert CONFIGURED_RULES in text, name
        assert "condition not recorded" not in text, name
        assert MARKER not in text, name


def test_a_record_without_the_key_says_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence, _ = _evidence(tmp_path, monkeypatch)
    manifest = json.loads(evidence.read_text(encoding="utf-8"))
    for entry in manifest["strategies"]:
        del entry["conditional"]
    evidence.write_text(json.dumps(manifest), encoding="utf-8")
    for name, text in _reports(tmp_path, evidence).items():
        assert "redact (condition not recorded)" in text, name
        assert CONDITIONAL not in text, name


def test_compile_explain_says_it_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    job = str(_job(tmp_path))
    shown = runner.invoke(app, ["validate", "compile", job, "--explain", "--json"])
    assert shown.exit_code == 0, shown.output
    columns = json.loads(shown.stdout)["tables"][0]["columns"]
    assert [c["conditional"] for c in columns] == [False, False, True, False]
    text = " ".join(runner.invoke(app, ["validate", "compile", job, "--explain"]).output.split())
    assert "condition" in text and CONFIGURED_RULES in text
    assert MARKER not in shown.stdout and MARKER not in text


@pytest.mark.parametrize(
    ("entry", "words"),
    [
        ({"strategy": "redact", "conditional": True}, CONDITIONAL),
        ({"strategy": "redact", "conditional": False}, "redact"),
        ({"strategy": "redact"}, "redact (condition not recorded)"),
        ({"strategy": "redact", "conditional": "yes"}, "redact (condition not recorded)"),
        ({"strategy": "passthrough", "conditional": True}, "passthrough"),
        ({"strategy": "", "conditional": False}, "no rule"),
    ],
)
def test_the_words_of_an_entry(entry: dict[str, object], words: str) -> None:
    assert strategy_words(entry) == words
