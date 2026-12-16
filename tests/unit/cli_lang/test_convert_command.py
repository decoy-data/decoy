"""`decoy convert`: both directions, and a refusal for anything it cannot express."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
import yaml
from tests.unit.cli_lang._programs import (
    BAD_STRATEGY,
    MARKER,
    MESSY,
    SCHEMA_BAD,
    TWO_MARKS,
    YAML_OK,
    bundled_decoy_twins,
)
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy._safe_messages import render
from decoy.cli.lang import _convert as convert_module
from decoy.lang import compile_text
from decoy.templates import get_template, template_names

runner = CliRunner()


def _convert(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(app, ["convert", *args])
    return result.exit_code, result.stdout, result.stderr


def _file(tmp_path: Path, text: str, name: str) -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


@pytest.mark.parametrize("name", sorted(template_names()))
def test_every_bundled_yaml_template_converts_and_compiles_back(name: str, tmp_path: Path) -> None:
    path = _file(tmp_path, get_template(name).body, f"{name}.yaml")
    code, out, err = _convert(str(path))
    assert code == 0, err
    assert compile_text(out).config == yaml.safe_load(get_template(name).body)


@pytest.mark.parametrize("name", sorted(bundled_decoy_twins()))
def test_every_twin_converts_to_the_yaml_of_its_template(name: str) -> None:
    code, out, err = _convert(str(bundled_decoy_twins()[name]))
    assert code == 0, err
    assert yaml.safe_load(out) == yaml.safe_load(get_template(name).body)


def test_yaml_to_decoy_to_yaml_gives_the_same_config(tmp_path: Path) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")
    out = tmp_path / "p.decoy"
    assert _convert(str(source), "-o", str(out))[0] == 0
    code, text, _ = _convert(str(out))
    assert code == 0
    assert yaml.safe_load(text) == yaml.safe_load(YAML_OK)


def test_output_file_matches_what_stdout_prints(tmp_path: Path) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")
    out = tmp_path / "p.decoy"
    _, printed, _ = _convert(str(source))
    assert _convert(str(source), "-o", str(out))[0] == 0
    assert out.read_text(encoding="utf-8") == printed


def test_a_marked_decoy_file_is_refused_with_one_finding_per_mark(tmp_path: Path) -> None:
    path = _file(tmp_path, TWO_MARKS, "p.decoy")
    out = tmp_path / "p.yaml"
    code, stdout, err = _convert(str(path), "-o", str(out))
    assert code == 1
    assert err.count("lang.unreviewed") == 2
    assert stdout == "" and not out.exists()
    result = runner.invoke(app, ["convert", str(path), "-o", str(out), "--json"])
    assert [p["code"] for p in json.loads(result.stdout)["problems"]] == ["lang.unreviewed"] * 2


def test_a_schema_invalid_decoy_file_is_refused_with_the_engine_code(tmp_path: Path) -> None:
    path = _file(tmp_path, SCHEMA_BAD, "p.decoy")
    result = runner.invoke(app, ["convert", str(path), "-o", str(tmp_path / "x.yaml"), "--json"])
    doc = json.loads(result.stdout)
    assert result.exit_code == 1 and doc["status"] == "error"
    assert not doc["code"].startswith(("lang.", "yaml."))
    assert not (tmp_path / "x.yaml").exists()


def test_a_decoy_compile_problem_is_refused_with_its_line(tmp_path: Path) -> None:
    path = _file(tmp_path, BAD_STRATEGY, "p.decoy")
    code, out, err = _convert(str(path))
    assert code == 1 and out == ""
    assert "lang.unknown_strategy" in err and "line " in err


def test_a_variable_token_is_refused_with_its_line_once(tmp_path: Path) -> None:
    """AT-10. Mutation: revert the prefix test in `_convert._gate_problem` to `yaml.`/`lang.`."""
    path = _file(tmp_path, MESSY.replace('"out/c.csv"', '"out/${env.RUN}.csv"'), "p.decoy")
    code, out, err = _convert(str(path))
    assert code == 1 and out == ""
    assert "config.variable_token" in err and "line " in err
    assert "line " + err.split("line ", 1)[1].split(":", 1)[0] + ": line " not in err
    assert "env.RUN" not in err


def test_a_config_the_language_cannot_write_is_not_convertible(tmp_path: Path) -> None:
    text = YAML_OK + "unknown_top_level_block_zz: 1\n"
    path = _file(tmp_path, text, "p.yaml")
    code, out, err = _convert(str(path))
    assert code == 1 and out == ""
    assert "lang.not_convertible" in err
    assert MARKER not in out + err


def test_a_convert_refusal_names_no_value(tmp_path: Path) -> None:
    path = _file(tmp_path, YAML_OK + "unknown_top_level_block_zz: 1\n", "p.yaml")
    converted, problems = convert_module._to_decoy(load_pipeline(path))
    assert converted is None
    assert [p.code for p in problems] == ["lang.not_convertible"]
    assert MARKER not in render(problems[0].message)


def test_json_without_an_output_file_is_a_usage_error(tmp_path: Path) -> None:
    path = _file(tmp_path, YAML_OK, "p.yaml")
    assert _convert(str(path), "--json")[0] == 2


def test_json_result_has_the_pinned_keys(tmp_path: Path) -> None:
    path = _file(tmp_path, YAML_OK, "p.yaml")
    out = tmp_path / "p.decoy"
    result = runner.invoke(app, ["convert", str(path), "-o", str(out), "--json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "command": "convert",
        "status": "ok",
        "from": "yaml",
        "to": "decoy",
        "output": str(out),
    }
    assert MARKER not in result.stdout


def test_an_output_that_is_the_input_is_a_usage_error(tmp_path: Path) -> None:
    path = _file(tmp_path, YAML_OK, "p.yaml")
    assert _convert(str(path), "-o", str(path))[0] == 2
    assert path.read_text(encoding="utf-8") == YAML_OK


def test_a_failing_output_write_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")
    out = _file(tmp_path, "old\n", "p.decoy")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError(5, f"{MARKER} cannot be replaced")

    monkeypatch.setattr("decoy._atomic.os.replace", boom)
    code, stdout, err = _convert(str(source), "-o", str(out))
    assert code == 3 and MARKER not in stdout + err
    assert out.read_text(encoding="utf-8") == "old\n"


def test_a_yaml_file_that_is_not_utf8_is_refused_by_its_loader_code(tmp_path: Path) -> None:
    path = tmp_path / "p.yaml"
    path.write_bytes(b"\xff\xfe" + MARKER.encode())
    code, out, err = _convert(str(path))
    assert code == 1 and "yaml.not_utf8" in err
    assert MARKER not in out + err


def test_converting_leaves_the_input_untouched(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY, "p.decoy")
    before = path.read_bytes()
    _convert(str(path))
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["p.decoy"]


def test_an_output_of_the_wrong_kind_is_a_usage_error_for_a_yaml_input(tmp_path: Path) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")
    existing = _file(tmp_path, "version: 2\n", "existing.yaml")
    assert _convert(str(source), "-o", str(existing))[0] == 2
    assert existing.read_bytes() == b"version: 2\n"


def test_an_output_of_the_wrong_kind_is_a_usage_error_for_a_decoy_input(tmp_path: Path) -> None:
    source = _file(tmp_path, MESSY, "p.decoy")
    existing = _file(tmp_path, "decoy 1\n", "existing.decoy")
    assert _convert(str(source), "-o", str(existing))[0] == 2
    assert existing.read_bytes() == b"decoy 1\n"


def test_the_failed_write_hint_says_no_file_when_the_target_is_new(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError(5, "x")

    monkeypatch.setattr("decoy._atomic.os.replace", boom)
    code, _, err = _convert(str(source), "-o", str(tmp_path / "new.decoy"))
    assert code == 3 and "no file was written" in err and "old file" not in err


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_a_new_output_is_owner_only_under_umask_022_and_an_existing_mode_is_kept(
    tmp_path: Path,
) -> None:
    source = _file(tmp_path, YAML_OK, "p.yaml")
    new = tmp_path / "new.decoy"
    old = _file(tmp_path, "decoy 1\n", "old.decoy")
    old.chmod(0o640)
    before = os.umask(0o022)
    try:
        assert _convert(str(source), "-o", str(new))[0] == 0
        assert _convert(str(source), "-o", str(old))[0] == 0
    finally:
        os.umask(before)
    assert stat.S_IMODE(new.stat().st_mode) == 0o600
    assert stat.S_IMODE(old.stat().st_mode) == 0o640
