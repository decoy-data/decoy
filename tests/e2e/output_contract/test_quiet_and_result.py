"""`--quiet` keeps a refusal's line, and `--result` is written for every outcome."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml

from tests.e2e.output_contract._project import decoy, document, pipeline


@pytest.mark.parametrize(
    "args",
    [
        ("validate", "bad.yaml"),
        ("validate", "preflight", "bad.yaml"),
        ("validate", "config", "bad.yaml"),
        ("run", "nope"),
        ("run", "p", "--rows", "3"),
        ("show", "strategy", "nope"),
        ("subset", "nope", "--dry-run"),
        ("project", "new", "/"),
        ("explain", "nope"),
    ],
)
def test_a_refusal_under_quiet_says_one_thing_on_stderr(
    args: tuple[str, ...], project: Path
) -> None:
    (project / "bad.yaml").write_text("version: 2\nnope: 1\n", "utf-8")
    result = decoy(*args, "--quiet")
    expected = decoy(*args).exit_code
    assert result.exit_code == expected != 0, result.output
    assert result.stdout == "", result.stdout
    lines = result.stderr.splitlines()
    assert len(lines) == 1 and lines[0].startswith("error:"), (lines, result.exception)
    assert "Operation failed" not in lines[0], lines


def _two_roots(project: Path) -> Path:
    path = pipeline(project, "two", {"strategy": "redact"})
    config = yaml.safe_load(path.read_text("utf-8"))
    for name in ("u", "t"):
        (project / f"r{name}").mkdir()
        config["targets"][name] = {
            "type": "file",
            "format": "csv",
            "path": str(project / f"r{name}" / "out.csv"),
        }
    config["sources"]["u"] = config["sources"]["t"]
    config["tables"].append({"name": "u", "columns": [{"name": "a", "strategy": "redact"}]})
    path.write_text(yaml.safe_dump(config), "utf-8")
    return path


def test_a_refusal_about_the_targets_still_writes_the_result(project: Path) -> None:
    _two_roots(project)
    result = decoy("run", "two", "--json", "--result", "r.json")
    assert result.exit_code == 1, result.output
    assert document(result)["result_status"]["file"] == "written", result.stdout
    assert json.loads((project / "r.json").read_text("utf-8"))["status"] != "success"


def test_a_target_that_is_the_source_still_writes_the_result(project: Path) -> None:
    (project / "out").mkdir(exist_ok=True)
    (project / "kept").mkdir()
    os.link(project / "p.csv", project / "kept" / "t.csv")
    result = decoy("run", "p", "--out-dir", "kept", "--json", "--result", "r.json")
    assert result.exit_code == 1, result.output
    assert (project / "r.json").is_file(), result.stdout


@pytest.mark.parametrize("onto", ["p.csv", "rt/out.csv"])
def test_a_result_on_a_file_of_the_run_is_still_not_written(onto: str, project: Path) -> None:
    _two_roots(project)
    target = project / onto
    target.write_text("kept\n", "utf-8") if onto != "p.csv" else None
    name = "p" if onto == "p.csv" else "two"
    before = target.read_text("utf-8")
    result = decoy("run", name, "--result", str(target), "--json")
    assert result.exit_code != 0, result.output
    assert target.read_text("utf-8") == before


def test_an_internal_error_still_writes_the_result(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("made up")

    monkeypatch.setattr(decoy_engine, "run_pipeline", broken)
    result = decoy("run", "p", "--json", "--result", "r.json")
    assert result.exit_code == 3, (result.output, result.exception)
    assert (project / "r.json").is_file(), result.stdout


def test_the_result_document_names_the_warnings_of_the_envelope(project: Path) -> None:
    assert decoy("run", "p").exit_code == 0
    base = project / "out" / "p"
    last = (base / "LATEST").read_text("utf-8").strip()
    later = "29990101T000000000000Z-deadbeef"
    (base / later).mkdir()
    for file in (base / last).iterdir():
        (base / later / file.name).write_bytes(file.read_bytes())
    (base / "LATEST").write_text(f"{later}\n", "utf-8")
    result = decoy("run", "p", "--json", "--result", "r.json")
    assert result.exit_code == 0, result.output
    shown = {w["code"] for w in document(result)["warnings"]}
    assert "delivery_pointer_moved" in shown, shown
    written = json.loads((project / "r.json").read_text("utf-8"))["warnings"]
    assert shown <= {w["code"] for w in written}, written


def test_fsck_is_clean_after_a_sample(project: Path) -> None:
    sample = decoy("run", "p", "--sample", "2")
    assert sample.exit_code == 0, sample.output
    checked = decoy("library", "fsck")
    assert checked.exit_code == 0, checked.output
