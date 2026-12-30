"""`decoy run` warns about keys of settings.json that nothing reads: how many and in which
known section, never a key that the user typed."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy import _resources
from decoy.__main__ import app

_KNOWN = "schema_version, resources.max_memory, resources.threads and fit.max_rows"
_PREVIEW = ["--rows", "1"]
_FLAGS = ["--threads", "1", "--max-memory", "1GiB"]
_MODES = pytest.mark.parametrize("extra", [[], _PREVIEW], ids=["run", "preview"])
# Built from parts: the shape of a credential, not one.
_TOKEN = "ghp_" + "q7Xk" * 9


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    (tmp_path / "home").mkdir()
    return tmp_path


def _pipeline(folder: Path, extra: list[str]) -> None:
    """A mask pipeline, or a generate one for a preview."""
    columns: dict[str, Any] = {"columns": [{"name": "v", "strategy": "redact"}]}
    source = {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
    sources: dict[str, Any] = {"t": source}
    if "--rows" in extra:
        ids = {"name": "v", "type": "sequence", "start": 1, "step": 1}
        columns, sources = {"row_count": 3, "generate_columns": [ids]}, {}
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": sources,
        "tables": [{"name": "t", **columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    (folder / "p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (folder / "in.csv").write_text("v\nalpha\n", encoding="utf-8")


def _settings(folder: Path, document: dict[str, Any]) -> None:
    body = {"schema_version": "1.0", **document}
    (folder / "home" / "settings.json").write_text(json.dumps(body), encoding="utf-8")


def _run(*extra: str) -> Result:
    return CliRunner().invoke(app, ["run", "p.yaml", *extra])


def _warned(result: Result) -> list[str]:
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    found = json.loads(result.stdout)["warnings"]
    return [w["message"] for w in found if w["code"] == "settings_key_unknown"]


_MISTYPED = {"resources": {"max_memroy": "913MiB"}, "scna": {"ml": "kept-value-913"}}


@_MODES
def test_unknown_keys_are_counted_and_placed(folder: Path, extra: list[str]) -> None:
    _pipeline(folder, extra)
    _settings(folder, _MISTYPED)
    result = _run("--json", *extra)
    [said] = _warned(result)
    assert said == (
        "settings.json: 2 unknown keys have no effect (in resources and elsewhere). "
        f"Decoy reads {_KNOWN}."
    )
    for typed_text in ("max_memroy", "scna", "913MiB", "kept-value-913"):
        assert typed_text not in result.stdout


@pytest.mark.parametrize(
    ("document", "said"),
    [
        ({"fit": {"rows": 1}}, "1 unknown key has no effect (in fit)"),
        ({"other": 1}, "1 unknown key has no effect"),
        (
            {"resources": {f"k{i}": 1 for i in range(12)}},
            "12 unknown keys have no effect (in resources)",
        ),
    ],
    ids=["one-in-fit", "top-level", "twelve"],
)
def test_the_count_is_the_true_number(folder: Path, document: dict[str, Any], said: str) -> None:
    _pipeline(folder, [])
    _settings(folder, document)
    assert _warned(_run("--json")) == [f"settings.json: {said}. Decoy reads {_KNOWN}."]


@_MODES
@pytest.mark.parametrize("fmt", [["--json"], []], ids=["json", "card"])
def test_a_typed_key_reaches_no_output(folder: Path, extra: list[str], fmt: list[str]) -> None:
    _pipeline(folder, extra)
    _settings(folder, {"resources": {_TOKEN: 1}, _TOKEN: 2})
    result = _run(*extra, *fmt)
    assert result.exit_code == 0, result.output
    assert "2 unknown keys" in result.output
    assert _TOKEN not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "document",
    [{}, {"resources": {"threads": 1, "max_memory": "auto"}, "fit": {"max_rows": 5}}],
    ids=["empty", "every-read-key"],
)
def test_a_settings_file_of_read_keys_gives_no_warning(
    folder: Path, document: dict[str, Any]
) -> None:
    _pipeline(folder, [])
    _settings(folder, document)
    assert _warned(_run("--json")) == []


@_MODES
@pytest.mark.parametrize("state", ["broken", "a-folder", "no-home"])
def test_settings_that_the_run_does_not_need_never_fail_it(
    folder: Path, monkeypatch: pytest.MonkeyPatch, state: str, extra: list[str]
) -> None:
    _pipeline(folder, extra)
    if state == "broken":
        (folder / "home" / "settings.json").write_text("{broken", encoding="utf-8")
    elif state == "a-folder":
        (folder / "home" / "settings.json").mkdir()
    else:

        def no_home() -> Path:
            raise RuntimeError("Could not determine home directory.")

        monkeypatch.setattr(_resources, "decoy_home", no_home)
    assert _warned(_run("--json", *_FLAGS, *extra)) == []
