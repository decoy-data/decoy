"""Each strategy entry says whether its rule has a condition, and every report shows it."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import compute_manifest_hash
from decoy.ui.strategy_entries import CONFIGURED_RULES, finding_words, strategy_words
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


def _cell(name: str, text: str, column: str) -> str:
    """The strategy cell of `column` in one rendered report."""
    if name == "md":
        return re.search(rf"\| t \| {column} \| ([^|]*?) \|", text)[1]  # type: ignore[index]
    if name == "html":
        return re.search(rf"<td>{column}</td> ?<td>([^<]*)</td>", text)[1]  # type: ignore[index]
    # The card's table draws no column lines: a cell ends where the next row or the note starts.
    ends = r"(?=[ │]+t[ │]+(?:id|all|some|short)[ │]|[ │]+The list names)"
    return re.search(rf"[ │]t[ │]+{column}[ │]+(.*?){ends}", text)[1].strip(" │")  # type: ignore[index]


def _listed(evidence: Path) -> dict[str, object]:
    shown = runner.invoke(app, ["report", "show", str(evidence), "--json"])
    assert shown.exit_code == 0, shown.output
    manifest = json.loads(shown.stdout)["manifest"]
    return {s["column"]: s.get("conditional", "not recorded") for s in manifest["strategies"]}


CONDITIONAL = "redact (has a condition)"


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
    assert _listed(evidence) == {"id": False, "all": False, "some": True, "short": False}
    for name, text in _reports(tmp_path, evidence).items():
        assert _cell(name, text, "some") == CONDITIONAL, name
        assert _cell(name, text, "all") == "redact", name
        assert _cell(name, text, "id") == "passthrough", name
        assert CONFIGURED_RULES in text and MARKER not in text, name
    # The stored record holds the same entries.
    library = json.loads(output)["library"]
    stored = runner.invoke(
        app, ["library", "show", library["evidence"], "--json", "--library", library["root"]]
    )
    assert stored.exit_code == 0, stored.output
    assert '"conditional": true' in " ".join(stored.stdout.split())


def _older(evidence: Path) -> None:
    """The file as a CLI without the key wrote it: no `conditional`, and its own hash."""
    manifest = json.loads(evidence.read_text(encoding="utf-8"))
    for entry in manifest["strategies"]:
        del entry["conditional"]
    manifest["manifest_hash"] = compute_manifest_hash(manifest)
    evidence.write_text(json.dumps(manifest), encoding="utf-8")


def test_a_record_without_the_key_says_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence, _ = _evidence(tmp_path, monkeypatch)
    _older(evidence)
    checked = runner.invoke(app, ["report", "verify", str(evidence)])
    assert checked.exit_code == 0, checked.output
    assert set(_listed(evidence).values()) == {"not recorded"}
    for name, text in _reports(tmp_path, evidence).items():
        assert _cell(name, text, "some") == "redact (condition not recorded)", name
        assert _cell(name, text, "id") == "passthrough (condition not recorded)", name


@pytest.mark.parametrize("bad", [MARKER, None, 1])
def test_a_conditional_that_is_no_bool_is_refused_by_name(
    bad: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence, _ = _evidence(tmp_path, monkeypatch)
    manifest = json.loads(evidence.read_text(encoding="utf-8"))
    manifest["strategies"][2]["conditional"] = bad
    manifest["manifest_hash"] = compute_manifest_hash(manifest)
    evidence.write_text(json.dumps(manifest), encoding="utf-8")
    for command in (
        ["report", "show", str(evidence), "--json"],
        ["report", "render", str(evidence), "-o", str(tmp_path / "r.md")],
        ["report", "verify", str(evidence)],
        ["report", "diff", str(evidence), str(evidence)],
    ):
        result = runner.invoke(app, command)
        assert result.exit_code != 0, command
        assert "conditional" in result.output and MARKER not in result.output, command


def test_report_integrity_words_the_strategy_beside_its_count() -> None:
    from decoy.cli.report._identity import source_identity_findings

    columns = [_column("c", "redact", when="c != 'x'")]
    found = source_identity_findings(
        {"c": ["x", "y"]},
        {"c": ["x", "REDACTED"]},
        "t",
        {"tables": [{"name": "t", "columns": columns}]},
        [],
    )
    assert found[0]["configured_strategy"] == "redact" and found[0]["conditional"] is True
    assert "under strategy 'redact (has a condition)'" in found[0]["message"]
    assert finding_words(found[0]) == CONDITIONAL
    assert finding_words({"configured_strategy": "hash"}) == "hash"


def test_compile_explain_says_it_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    job = str(_job(tmp_path))
    shown = runner.invoke(app, ["validate", "compile", job, "--explain", "--json"])
    assert shown.exit_code == 0, shown.output
    columns = json.loads(shown.stdout)["tables"][0]["columns"]
    assert [c["conditional"] for c in columns] == [False, False, True, False]
    text = " ".join(runner.invoke(app, ["validate", "compile", job, "--explain"]).output.split())
    assert "(has a" in text and CONFIGURED_RULES in text
    assert MARKER not in shown.stdout and MARKER not in text


@pytest.mark.parametrize(
    ("entry", "words"),
    [
        ({"strategy": "redact", "conditional": True}, CONDITIONAL),
        ({"strategy": "redact", "conditional": False}, "redact"),
        ({"strategy": "redact"}, "redact (condition not recorded)"),
        ({"strategy": "redact", "conditional": "yes"}, "redact (condition not recorded)"),
        ({"strategy": "passthrough", "conditional": True}, "passthrough (has a condition)"),
        ({"strategy": "passthrough", "conditional": False}, "passthrough"),
        ({"strategy": "passthrough"}, "passthrough (condition not recorded)"),
        ({"strategy": "", "conditional": False}, "no rule"),
    ],
)
def test_the_words_of_an_entry(entry: dict[str, object], words: str) -> None:
    assert strategy_words(entry) == words
