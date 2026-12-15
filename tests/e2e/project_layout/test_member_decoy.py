"""AT-S4-1 to AT-S4-5 and AT-S4-8: `pipelines/<name>/pipeline.decoy` is a project member.

A folder holding both `pipeline.yaml` and `pipeline.decoy` is refused with
`layout.pipeline_file_ambiguous` on every route that finds a member, and the refusal names the
folder and nothing from either file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import LayoutError, member_destination
from tests.csv_sources import csv_source

runner = CliRunner()
MARKER = "kind: decoy-project/v1\n"
CODE = "layout.pipeline_file_ambiguous"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need POSIX here")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    return folder


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "decoy.yaml").write_text(MARKER, encoding="utf-8")
    return root


def _config(root: Path, tag: str) -> dict[str, object]:
    src = root / "data" / f"{tag}.csv"
    src.parent.mkdir(exist_ok=True)
    emails = pd.Series(["a@example.com", "b@example.com"], dtype="string")
    pd.DataFrame({"email": emails}).to_csv(src, index=False)
    return {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"a": csv_source(src)},
        "tables": [{"name": "a", "columns": [{"name": "email", "strategy": "redact"}]}],
        "targets": {"a": {"type": "file", "format": "csv", "path": "masked.csv"}},
    }


def _yaml_member(root: Path, name: str) -> Path:
    path = root / "pipelines" / name / "pipeline.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(_config(root, name)), encoding="utf-8")
    return path


def _decoy_member(root: Path, name: str) -> Path:
    """A `pipeline.decoy` made by `decoy convert` from a YAML twin kept outside the project."""
    twin = root.parent / f"{name}-twin.yaml"
    twin.write_text(yaml.safe_dump(_config(root, name)), encoding="utf-8")
    path = root / "pipelines" / name / "pipeline.decoy"
    path.parent.mkdir(parents=True, exist_ok=True)
    made = runner.invoke(app, ["convert", str(twin), "-o", str(path), "--quiet"])
    assert made.exit_code == 0, made.output
    return path


def _both(root: Path, name: str = "orders") -> tuple[Path, Path]:
    return _yaml_member(root, name), _decoy_member(root, name)


def _assert_ambiguous(result: object, folder: Path) -> None:
    output = result.output  # type: ignore[attr-defined]
    assert result.exit_code == EXIT_INPUT, output  # type: ignore[attr-defined]
    assert str(folder) in output
    assert "a@example.com" not in output and "redact" not in output


# --- AT-S4-1: a lone `pipeline.decoy` is a member ---------------------------------------------


def test_a_lone_decoy_file_is_a_member_for_run_validate_and_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    member = _decoy_member(root, "orders")
    monkeypatch.chdir(root)

    validated = runner.invoke(app, ["validate", "config", "orders"])
    assert validated.exit_code == 0, validated.output
    ran = runner.invoke(app, ["run", "orders", "--quiet"])
    assert ran.exit_code == 0, ran.output
    assert any((root / "out" / "orders").glob("*/masked.csv"))

    shown = runner.invoke(app, ["project", "show", "--json"])
    assert shown.exit_code == 0, shown.output
    rows = json.loads(shown.stdout)["pipelines"]
    assert [(r["name"], r["yaml"]) for r in rows] == [("orders", "pipelines/orders/pipeline.decoy")]
    assert member.is_file()

    human = runner.invoke(app, ["project", "show"])
    assert human.exit_code == 0, human.output
    assert "File" in human.output and "YAML" not in human.output


def test_bare_run_picks_a_lone_decoy_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    _decoy_member(root, "orders")
    monkeypatch.chdir(root)
    ran = runner.invoke(app, ["run", "--quiet"])
    assert ran.exit_code == 0, ran.output


# --- AT-S4-2: both files is one refusal on every route ----------------------------------------


def test_both_files_refuse_on_every_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _project(tmp_path)
    _both(root)
    folder = root / "pipelines" / "orders"
    monkeypatch.chdir(root)
    for argv in (
        ["run", "orders"],
        ["validate", "config", "orders"],
        ["run"],
        ["run", "--all"],
        ["run", "ordrs"],
        ["project", "show"],
    ):
        result = runner.invoke(app, argv)
        _assert_ambiguous(result, folder)


def test_both_files_refuse_in_json_with_the_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    _both(root)
    monkeypatch.chdir(root)
    for argv in (
        ["run", "orders", "--json"],
        ["run", "--json"],
        ["run", "ordrs", "--json"],
        ["run", "--all", "--json"],
        ["project", "show", "--json"],
        ["validate", "config", "orders", "--json"],
    ):
        result = runner.invoke(app, argv)
        assert result.exit_code == EXIT_INPUT, argv
        assert json.loads(result.stdout)["code"] == CODE, argv


def test_init_refuses_when_the_other_kind_alone_exists_and_keeps_its_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    existing = _decoy_member(root, "orders")
    before = existing.read_bytes()
    monkeypatch.chdir(root)
    result = runner.invoke(
        app, ["init", "orders", "--preset", "minimal", "--yaml", "--yes", "--quiet"]
    )
    _assert_ambiguous(result, root / "pipelines" / "orders")
    assert existing.read_bytes() == before
    assert not (root / "pipelines" / "orders" / "pipeline.yaml").exists()


def test_member_destination_refuses_the_other_kind(tmp_path: Path) -> None:
    folder = tmp_path / "pipelines" / "x"
    folder.mkdir(parents=True)
    (folder / "pipeline.decoy").write_text("x", encoding="utf-8")
    assert member_destination(tmp_path, "x", "decoy") == folder / "pipeline.decoy"
    with pytest.raises(LayoutError) as caught:
        member_destination(tmp_path, "x", "yaml")
    assert caught.value.code == CODE
    assert str(folder) in caught.value.message


# --- AT-S4-3: project list reports the project invalid ----------------------------------------


def test_project_list_reports_the_project_with_the_code_not_a_lower_count(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path)
    _yaml_member(root, "other")
    _both(root)
    result = runner.invoke(app, ["project", "list", str(root.parent), "--json"])
    assert result.exit_code == 0, result.output
    record = json.loads(result.stdout)
    assert record["projects"] == []
    assert [w["code"] for w in record["warnings"]] == [CODE]


# --- AT-S4-5: a linked pipeline.decoy is not a member -----------------------------------------


@posix_only
def test_a_linked_decoy_file_is_not_a_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    real = _decoy_member(root, "real")
    folder = root / "pipelines" / "linked"
    folder.mkdir(parents=True)
    (folder / "pipeline.decoy").symlink_to(real)
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["project", "show", "--json"])
    assert result.exit_code == 0, result.output
    assert [r["name"] for r in json.loads(result.stdout)["pipelines"]] == ["real"]
    ran = runner.invoke(app, ["run", "linked"])
    assert ran.exit_code == EXIT_INPUT
    assert "No pipeline with that name" in ran.output


# --- AT-S4-8: convert into a member folder warns when the sibling is there --------------------


def _converted(root: Path, tmp_path: Path, name: str) -> tuple[Path, Path]:
    twin = tmp_path / f"{name}-in.yaml"
    twin.write_text(yaml.safe_dump(_config(root, name)), encoding="utf-8")
    return twin, root / "pipelines" / name / "pipeline.decoy"


def test_convert_into_a_folder_with_the_sibling_warns_and_keeps_it(tmp_path: Path) -> None:
    root = _project(tmp_path)
    sibling = _yaml_member(root, "orders")
    kept = sibling.read_bytes()
    twin, out = _converted(root, tmp_path, "orders")
    result = runner.invoke(app, ["convert", str(twin), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file() and sibling.read_bytes() == kept
    assert "ambiguous" in result.output
    assert "a@example.com" not in result.output


def test_convert_json_keeps_stdout_one_record_and_warns_on_stderr(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _yaml_member(root, "orders")
    twin, out = _converted(root, tmp_path, "orders")
    result = CliRunner().invoke(app, ["convert", str(twin), "-o", str(out), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "ok"
    assert "ambiguous" in result.stderr


def test_convert_into_a_folder_without_the_sibling_does_not_warn(tmp_path: Path) -> None:
    root = _project(tmp_path)
    twin, out = _converted(root, tmp_path, "orders")
    out.parent.mkdir(parents=True)
    result = runner.invoke(app, ["convert", str(twin), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "ambiguous" not in result.output


# --- explicit path, claim, init -o, and the outside-project warning -----------------------------


def test_an_explicit_path_to_either_file_refuses_when_both_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    yaml_file, decoy_file = _both(root)
    monkeypatch.chdir(root)
    for member in (decoy_file, yaml_file):
        result = runner.invoke(app, ["run", str(member), "--quiet"])
        _assert_ambiguous(result, root / "pipelines" / "orders")
    assert not (root / "out" / "orders").exists()


def test_run_yaml_convert_delete_yaml_then_run_the_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    member = _yaml_member(root, "orders")
    monkeypatch.chdir(root)
    first = runner.invoke(app, ["run", "orders", "--quiet"])
    assert first.exit_code == 0, first.output
    out = root / "pipelines" / "orders" / "pipeline.decoy"
    converted = runner.invoke(app, ["convert", str(member), "-o", str(out), "--quiet"])
    assert converted.exit_code == 0, converted.output
    member.unlink()
    second = runner.invoke(app, ["run", "orders", "--quiet"])
    assert second.exit_code == 0, second.output
    assert "pipeline_name_collision" not in second.output


def test_init_output_onto_a_member_path_refuses_when_the_other_kind_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    existing = _decoy_member(root, "orders")
    before = existing.read_bytes()
    monkeypatch.chdir(root)
    target = root / "pipelines" / "orders" / "pipeline.yaml"
    result = runner.invoke(
        app, ["init", "--preset", "minimal", "-o", str(target), "--yes", "--quiet"]
    )
    _assert_ambiguous(result, root / "pipelines" / "orders")
    assert existing.read_bytes() == before and not target.exists()


def test_a_directory_named_like_the_other_file_does_not_block_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    (root / "pipelines" / "orders" / "pipeline.decoy").mkdir(parents=True)
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["init", "orders", "--preset", "minimal", "--yes", "--quiet"])
    assert CODE not in result.output


def test_convert_outside_a_project_does_not_warn(tmp_path: Path) -> None:
    twin = tmp_path / "pipeline.yaml"
    twin.write_text(yaml.safe_dump(_config(_project(tmp_path), "x")), encoding="utf-8")
    result = runner.invoke(app, ["convert", str(twin), "-o", str(tmp_path / "pipeline.decoy")])
    assert result.exit_code == 0, result.output
    assert "ambiguous" not in result.output


@posix_only
def test_convert_does_not_warn_for_a_linked_sibling(tmp_path: Path) -> None:
    root = _project(tmp_path)
    folder = root / "pipelines" / "orders"
    folder.mkdir(parents=True)
    real = _yaml_member(root, "real")
    (folder / "pipeline.yaml").symlink_to(real)
    twin, out = _converted(root, tmp_path, "orders")
    result = runner.invoke(app, ["convert", str(twin), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "ambiguous" not in result.output
