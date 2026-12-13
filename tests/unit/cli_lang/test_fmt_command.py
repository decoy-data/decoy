"""`decoy fmt`: the canonical layout, idempotent and lossless, with value-free refusals."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from tests.unit.cli_lang._programs import (
    BROKEN,
    MARKED,
    MARKER,
    MESSY,
    bundled_decoy_twins,
)
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")


def _fmt(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(app, ["fmt", *args])
    return result.exit_code, result.stdout, result.stderr


def _file(tmp_path: Path, text: str, name: str = "p.decoy") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


@pytest.mark.parametrize("name", sorted(bundled_decoy_twins()))
def test_a_bundled_twin_is_unchanged_and_passes_check(name: str) -> None:
    twin = bundled_decoy_twins()[name]
    code, out, _ = _fmt(str(twin), "--check")
    assert code == 0
    code, out, _ = _fmt(str(twin))
    assert code == 0 and out == twin.read_text(encoding="utf-8")


def test_a_reordered_file_is_printed_in_the_canonical_layout(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    code, out, _ = _fmt(str(path))
    assert code == 0
    assert out != MESSY
    assert out.index("let h") < out.index("mask customers")
    assert path.read_text(encoding="utf-8") == MESSY  # printing never writes


def test_check_exits_1_for_a_changed_file_and_writes_nothing(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    code, _, _ = _fmt(str(path), "--check")
    assert code == 1
    assert path.read_text(encoding="utf-8") == MESSY


def test_write_replaces_the_file_and_a_second_check_passes(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    assert _fmt(str(path), "--write")[0] == 0
    assert path.read_text(encoding="utf-8") != MESSY
    assert _fmt(str(path), "--check")[0] == 0


def test_formatting_is_idempotent(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    _fmt(str(path), "--write")
    once = path.read_bytes()
    _fmt(str(path), "--write")
    assert path.read_bytes() == once


def test_an_unchanged_file_is_not_rewritten(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    _fmt(str(path), "--write")
    before = path.stat()
    os.utime(path, ns=(1, 1))
    _fmt(str(path), "--write")
    assert path.stat().st_mtime_ns == 1
    assert before.st_size == path.stat().st_size


@posix_only
def test_write_keeps_the_mode_of_an_existing_file(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    path.chmod(0o640)
    assert _fmt(str(path), "--write")[0] == 0
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_comments_and_review_marks_are_kept(tmp_path: Path) -> None:
    path = _file(tmp_path, MARKED)
    assert _fmt(str(path), "--write")[0] == 0
    text = path.read_text(encoding="utf-8")
    for comment in ("# Nightly export", "# the one pipeline", "# fixed", "# main table"):
        assert comment in text
    assert "# the key" in text and "# contact details" in text and "# end of pipeline" in text
    assert "faker(person_email) ?" in text


def test_a_failing_write_leaves_the_original_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _file(tmp_path, MESSY)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError(5, f"{MARKER} cannot be replaced")

    monkeypatch.setattr("decoy._atomic.os.replace", boom)
    code, out, err = _fmt(str(path), "--write")
    assert code == 3
    assert path.read_text(encoding="utf-8") == MESSY
    assert MARKER not in out + err
    assert [p.name for p in tmp_path.iterdir()] == ["p.decoy"]


def test_a_syntax_error_is_exit_1_with_its_line_and_no_file_text(tmp_path: Path) -> None:
    path = _file(tmp_path, BROKEN)
    code, out, err = _fmt(str(path))
    assert code == 1
    assert "line " in err and "lang." in err
    assert MARKER not in out + err
    assert path.read_text(encoding="utf-8") == BROKEN


def test_a_syntax_error_in_json_mode_lists_its_problems(tmp_path: Path) -> None:
    path = _file(tmp_path, BROKEN)
    result = runner.invoke(app, ["fmt", str(path), "--json"])
    doc = json.loads(result.stdout)
    assert result.exit_code == 1
    assert doc["command"] == "fmt" and doc["status"] == "error"
    assert doc["code"].startswith("lang.") and doc["problems"][0]["code"] == doc["code"]
    assert MARKER not in result.stdout


def test_a_yaml_path_is_a_usage_error(tmp_path: Path) -> None:
    path = _file(tmp_path, "version: 2\n", "p.yaml")
    code, _, err = _fmt(str(path))
    assert code == 2
    assert "version" not in err


def test_write_and_check_together_are_a_usage_error(tmp_path: Path) -> None:
    assert _fmt(str(_file(tmp_path, MESSY)), "--write", "--check")[0] == 2


def test_a_file_that_is_not_utf8_is_refused_by_code(tmp_path: Path) -> None:
    path = tmp_path / "p.decoy"
    path.write_bytes(b"decoy 1\n\xff\xfe " + MARKER.encode())
    code, out, err = _fmt(str(path))
    assert code == 1 and "lang.not_utf8" in err
    assert MARKER not in out + err


def test_a_missing_file_is_an_input_failure_from_the_shared_check(tmp_path: Path) -> None:
    # The shared path check names the path as typed (a file name is structure, not a value).
    code, out, err = _fmt(str(tmp_path / "gone.decoy"))
    assert code == 1
    assert "layout.input_missing" in out + err


def test_json_result_has_the_pinned_keys(tmp_path: Path) -> None:
    path = _file(tmp_path, MESSY)
    result = runner.invoke(app, ["fmt", str(path), "--json"])
    assert json.loads(result.stdout) == {
        "command": "fmt",
        "status": "ok",
        "file": str(path),
        "changed": True,
    }
    result = runner.invoke(app, ["fmt", str(path), "--check", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["status"] == "needs_format"


def test_a_formatted_file_never_loses_a_rule_or_a_comment(tmp_path: Path) -> None:
    from decoy.lang import lower_text

    path = _file(tmp_path, MARKED)
    before = lower_text(MARKED)
    assert _fmt(str(path), "--write")[0] == 0
    after = lower_text(path.read_text(encoding="utf-8"))
    assert after.config == before.config
    assert len(after.unreviewed) == len(before.unreviewed) == 1
