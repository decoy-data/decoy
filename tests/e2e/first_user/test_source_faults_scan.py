"""A source file that cannot be read gets one code, one sentence and one exit in `validate`,
`scan` and `init`."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

_PIPELINE = """\
version: 2
global_settings: {{seed: 1}}
sources: {{t: {{type: file, format: csv, has_header: true, path: {name}}}}}
tables: [{{name: t, columns: [{{name: name, strategy: redact}}]}}]
targets: {{t: {{type: file, format: csv, path: out.csv}}}}
"""

_FAULTS = [
    pytest.param("t.csv", b"name\nZo\xeb\n", "source_file.not_utf8", id="not_utf8"),
    pytest.param("t.csv", b"", "source_file.empty", id="empty"),
    pytest.param("t.csv", b'name\n"x\ny\n', "source_file.unterminated_quote", id="open_quote"),
    pytest.param(
        "t.csv.gz",
        gzip.compress(b"name\nx\n" * 500)[:30],
        "source_file.damaged_compressed",
        id="cut_gzip",
    ),
]


def _json(*argv: str) -> tuple[int, dict]:
    result = runner.invoke(app, ["--no-update-check", *argv, "--json"])
    return result.exit_code, json.loads(result.stdout)


@pytest.mark.parametrize(("name", "data", "code"), _FAULTS)
def test_scan_and_init_refuse_a_source_as_validate_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, data: bytes, code: str
) -> None:
    monkeypatch.chdir(tmp_path)
    Path(name).write_bytes(data)
    Path("p.yaml").write_text(_PIPELINE.format(name=name))
    exit_code, document = _json("validate", "p.yaml")
    said = next(m["message"] for m in document["messages"] if m["severity"] == "error")
    assert (exit_code, said.partition(":")[0]) == (1, code)
    # The same line without the source name: a scan's table is named after the typed file.
    line = f"{code}: " + said.partition(" (")[2].removesuffix(")")

    exit_code, document = _json("scan", name, "--has-header")
    assert (exit_code, document["code"], document["error"]) == (1, code, line)

    scaffold = ["init", name, "--has-header", "-o", "new.yaml"]
    if name.endswith(".gz"):
        # Without `--format` a `.gz` argument is not read as a source.
        exit_code, document = _json(*scaffold)
        assert (exit_code, document.get("code")) == (1, None), document
        assert "source_file." not in document["error"]
        assert not Path("new.yaml").exists()
        scaffold += ["--format", "delimited"]
    exit_code, document = _json(*scaffold)
    assert (exit_code, document["code"], document["error"]) == (1, code, line)
    assert not Path("new.yaml").exists()


_PRESET_FAULTS = [p for p in _FAULTS if not p.values[0].endswith(".gz")]


def _streams(*argv: str) -> tuple[int, str, str]:
    result = runner.invoke(app, ["--no-update-check", *argv], env={"COLUMNS": "300"})
    return result.exit_code, result.stdout, result.stderr


@pytest.mark.parametrize("preset", ["minimal", "generate"])
@pytest.mark.parametrize(("name", "data", "code"), _PRESET_FAULTS)
def test_a_preset_refuses_a_source_as_init_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preset: str, name: str, data: bytes, code: str
) -> None:
    monkeypatch.chdir(tmp_path)
    Path(name).write_bytes(data)
    plain = ["init", "--source", name, "--has-header", "-o", "new.yaml", "--yes"]
    by_preset = [*plain, "--preset", preset]
    scanned = ["init", name, "--has-header", "-o", "new.yaml"]

    exit_code, document = _json(*scanned)
    line = document["error"]
    assert (exit_code, document["code"]) == (1, code)
    assert _json(*by_preset) == (1, document)
    assert name not in line and str(tmp_path) not in line

    for mode in ([], ["--quiet"]):
        assert _streams(*by_preset, *mode) == _streams(*scanned, *mode)
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]
