"""Small texts and reports a user reads: `report show` flags, evidence input entries, the
`--result` help and the warning for a key of settings.json that Decoy does not read."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

import pytest
import typer
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

_CSV_SOURCE = {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
_LAYOUT = {"columns": [{"name": "v", "start": 0, "width": 8}]}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    (tmp_path / "home").mkdir()
    (tmp_path / "in.csv").write_text("v\nalpha\nbravo\n", encoding="utf-8")
    return tmp_path


def _pipeline(folder: Path, source: dict[str, Any] | None = None) -> None:
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": source or _CSV_SOURCE},
        "tables": [{"name": "t", "columns": [{"name": "v", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def _decoy(*args: str) -> Any:
    return CliRunner().invoke(app, list(args))


def _option_help(command: str, name: str) -> str:
    """The help of one option from the option object, not from the wrapped screen."""
    group: Any = typer.main.get_command(app)
    for word in command.split():
        group = group.commands[word]
    [option] = [p for p in group.params if name in getattr(p, "opts", [])]
    return " ".join(str(option.help).split())


def _evidence(folder: Path) -> None:
    result = _decoy("run", "p.yaml", "--evidence-out", "ev.json")
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("fmt", ["html", "markdown"])
def test_format_without_output_is_one_warning_line(folder: Path, fmt: str) -> None:
    _pipeline(folder)
    _evidence(folder)
    plain = _decoy("report", "show", "ev.json")
    named = _decoy("report", "show", "ev.json", "--format", fmt)
    assert (named.exit_code, named.stdout) == (0, plain.stdout)
    assert plain.stderr == ""
    [line] = [line for line in named.stderr.splitlines() if line.strip()]
    assert "--format" in line and "--output" in line


@pytest.mark.parametrize("extra", [["--json"], ["--output", "r.md"]], ids=["json", "output"])
def test_no_warning_where_json_or_a_report_is_written(folder: Path, extra: list[str]) -> None:
    _pipeline(folder)
    _evidence(folder)
    result = _decoy("report", "show", "ev.json", "--format", "markdown", *extra)
    assert result.exit_code == 0 and result.stderr == "", result.output


def test_the_show_help_says_that_output_writes_html(folder: Path) -> None:
    assert "HTML" in _option_help("report show", "--output")
    assert "requires --format" not in _option_help("report show", "--output")
    assert "no effect" in _option_help("report show", "--format")


@pytest.mark.parametrize("fmt", ["csv", "fixed_width"])
def test_an_evidence_input_entry_records_its_format(folder: Path, fmt: str) -> None:
    source = None
    if fmt == "fixed_width":
        (folder / "in.dat").write_text("alpha   \nbravo   \n", encoding="utf-8")
        source = {"type": "file", "format": fmt, "path": "in.dat", "layout": _LAYOUT}
    _pipeline(folder, source)
    _evidence(folder)
    manifest = json.loads((folder / "ev.json").read_text(encoding="utf-8"))
    entry = manifest["input_fingerprints"]["t"]
    assert entry["format"] == fmt
    if fmt == "fixed_width":
        assert [c["name"] for c in entry["layout"]["columns"]] == ["v"]
    else:
        assert "layout" not in entry
    verified = _decoy("report", "verify", "ev.json")
    assert verified.exit_code == 0, verified.output


def test_the_result_help_says_when_no_file_stands(folder: Path) -> None:
    text = _option_help("run", "--result")
    assert "runs out of memory may leave no file" in text
    assert "refused before it starts replaces only an empty file or an earlier result" in text


def _settings(folder: Path, document: dict[str, Any]) -> None:
    body = {"schema_version": "1.0", **document}
    (folder / "home" / "settings.json").write_text(json.dumps(body), encoding="utf-8")


def _unknown(doc: dict[str, Any]) -> list[str]:
    return [w["message"] for w in doc["warnings"] if w["code"] == "settings_key_unknown"]


_MISTYPED = {"resources": {"max_memroy": "913MiB"}, "scna": {"ml": "kept-value-913"}}


@pytest.mark.parametrize("extra", [[], ["--rows", "1"]], ids=["run", "preview"])
def test_a_mistyped_settings_key_is_a_warning(folder: Path, extra: list[str]) -> None:
    _pipeline(folder)
    _settings(folder, _MISTYPED)
    result = _decoy("run", "p.yaml", "--json", *extra)
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    said = " ".join(_unknown(json.loads(result.stdout)))
    assert "resources.max_memroy" in said and "scna" in said
    assert "913" not in result.stdout


def test_the_warning_shows_on_the_run_card(folder: Path) -> None:
    _pipeline(folder)
    _settings(folder, _MISTYPED)
    result = _decoy("run", "p.yaml")
    assert result.exit_code == 0, result.output
    assert "max_memroy" in result.output and "913" not in result.output


def test_a_key_that_looks_like_a_value_is_not_named(folder: Path) -> None:
    _pipeline(folder)
    _settings(folder, {"resources": {"qa@example.invalid": 1}})
    result = _decoy("run", "p.yaml", "--json")
    assert result.exit_code == 0, result.output
    [said] = _unknown(json.loads(result.stdout))
    assert "example.invalid" not in result.stdout + result.stderr
    assert re.search(r"<withheld>", said)


@pytest.mark.parametrize(
    "document",
    [{}, {"resources": {"threads": 1, "max_memory": "auto"}, "fit": {"max_rows": 5}}],
    ids=["empty", "every-read-key"],
)
def test_a_settings_file_of_read_keys_gives_no_warning(
    folder: Path, document: dict[str, Any]
) -> None:
    _pipeline(folder)
    _settings(folder, document)
    result = _decoy("run", "p.yaml", "--json")
    assert result.exit_code == 0, result.output
    assert _unknown(json.loads(result.stdout)) == []


def test_a_broken_settings_file_that_nothing_reads_stays_silent(folder: Path) -> None:
    _pipeline(folder)
    (folder / "home" / "settings.json").write_text("{broken", encoding="utf-8")
    result = _decoy("run", "p.yaml", "--json", "--threads", "1", "--max-memory", "1GiB")
    assert result.exit_code == 0, result.output
    assert _unknown(json.loads(result.stdout)) == []
