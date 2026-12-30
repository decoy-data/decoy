"""The status word agrees with the exit code, and a refusal is one document with a `code`."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.output_contract._project import decoy, document, pipeline

_KEPT = {"strategy": "truncate", "namespace": "n", "provider_config": {"length": 3}}


def test_a_run_that_the_enforced_check_blocks_is_not_ok(project: Path) -> None:
    pipeline(project, "lk", _KEPT)
    result = decoy("run", "lk", "--check-output-enforce", "--json")
    assert result.exit_code == 4, result.output
    found = document(result)
    assert found["status"] == "findings" and found["result"]["status"] == "findings", found


def test_a_run_with_exit_0_is_ok(project: Path) -> None:
    result = decoy("run", "p", "--json")
    assert result.exit_code == 0, result.output
    assert document(result)["status"] == "ok"


def test_run_all_that_fails_says_error(project: Path) -> None:
    pipeline(project, "bad", {"strategy": "fpe", "namespace": "n"}, "qqq\n7\n")
    result = decoy("run", "--all", "--json")
    assert result.exit_code != 0
    assert document(result)["status"] == "error", result.stdout


@pytest.mark.parametrize(
    "args",
    [
        ("list", "strategies", "--zzz", "--json"),
        ("run", "--zzz", "--json"),
        ("validate", "--zzz", "--json"),
        ("show", "schema", "--zzz", "--json"),
        ("nosuchcmd", "--json"),
    ],
)
def test_an_unknown_word_before_json_is_still_one_document(
    args: tuple[str, ...], project: Path
) -> None:
    result = decoy(*args)
    assert result.exit_code == 2, result.output
    found = document(result)
    assert found["status"] == "error" and found["code"] == "cli.usage", found


def test_schema_to_a_file_says_where_it_went(project: Path) -> None:
    result = decoy("schema", "-o", "s.json", "--json")
    assert result.exit_code == 0, result.output
    found = document(result)
    assert found["status"] == "ok" and found["output"].endswith("s.json"), found
    assert (project / "s.json").read_text("utf-8").startswith('{"command": "schema"')


@pytest.mark.parametrize(
    ("name", "column", "cells", "code"),
    [
        ("f", {"strategy": "fpe", "namespace": "n"}, "qqq\n7\n", "fpe_unencryptable"),
        ("o", {"strategy": "redact"}, "x\n", "atomic_write_failed"),
    ],
)
def test_a_failed_run_has_the_code_as_a_member(
    name: str, column: dict[str, object], cells: str, code: str, project: Path
) -> None:
    pipeline(project, name, column, cells)
    extra: tuple[str, ...] = ()
    if name == "o":
        (project / "ro").mkdir()
        (project / "ro").chmod(0o500)
        extra = ("--out-dir", "ro")
    result = decoy("run", name, "--json", *extra)
    (project / "ro").chmod(0o700) if extra else None
    assert result.exit_code != 0, result.output
    assert document(result).get("code", "").startswith(code), result.stdout


def test_an_output_folder_that_cannot_be_used_has_its_code(project: Path) -> None:
    result = decoy("run", "p", "--out-dir", "no/such/x", "--json")
    assert result.exit_code == 1, result.output
    assert document(result)["code"] == "layout.output_dir_unusable", result.stdout


def test_running_out_of_memory_is_exit_5(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy_engine.disguises

    def full() -> None:
        raise MemoryError

    monkeypatch.setattr(decoy_engine.disguises, "load_disguises", full)
    result = decoy("list", "disguises", "--json")
    assert result.exit_code == 5, (result.output, result.exception)
    found = document(result)
    assert found["status"] == "error" and "memory" in found["error"], found
