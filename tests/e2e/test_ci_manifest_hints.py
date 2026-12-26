"""`decoy ci check` says on stderr what is wrong with a manifest, with schema words only."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy.cli.exit_codes import EXIT_INPUT
from tests.ci_support import MANIFEST_NAME, ci_check, ci_manifest, make_repo, run_decoy, write

MARKER = "zzmarker"
SCHEMA = "schema_version: decoy-ci/v1\n"
PIPELINE = "pipelines:\n  - id: p\n    path: p.yaml\n"


def _refused(repo: Path, *args: str, manifest: str = MANIFEST_NAME) -> str:
    proc = ci_check(repo, "--format", "json", *args, manifest=manifest)
    assert proc.returncode == EXIT_INPUT, proc.stderr
    assert MARKER not in proc.stdout.lower() + proc.stderr.lower()
    return proc.stderr


def test_no_argument_and_no_manifest_names_the_default_file(tmp_path: Path) -> None:
    proc = run_decoy(["ci", "check"], make_repo(tmp_path / "repo"))
    assert proc.returncode == EXIT_INPUT, proc.stderr
    assert "could not read the CI manifest .decoy-ci.yaml." in proc.stderr


def test_a_typed_path_stays_hidden(tmp_path: Path) -> None:
    stderr = _refused(make_repo(tmp_path / "repo"), manifest=f"{MARKER}.yaml")
    assert "could not read the CI manifest (a location, not shown)." in stderr
    assert ".decoy-ci.yaml." not in stderr


@pytest.mark.parametrize(
    ("text", "field"),
    [
        (SCHEMA + f"pipeline: {MARKER}\n", "pipelines"),
        (SCHEMA + f"pipelines:\n  - id: {MARKER.upper()}\n    path: p.yaml\n", "pipelines[0].id"),
        (
            SCHEMA + PIPELINE + f"checks:\n  validation:\n    mode: {MARKER}\n",
            "checks.validation.mode",
        ),
        (f"version: 2\ntables:\n  - name: {MARKER}\n", "schema_version"),
    ],
    ids=["misspelled_key", "upper_case_id", "bad_value", "pipeline_file"],
)
def test_an_invalid_manifest_names_the_field_and_the_schema(
    tmp_path: Path, text: str, field: str
) -> None:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, text)
    stderr = _refused(repo)
    assert f"not a valid decoy-ci/v1 manifest (field: {field})." in stderr
    assert "docs/ci-contracts.md" in stderr


@pytest.mark.parametrize(
    "text",
    [
        f"{MARKER}: [\n",
        SCHEMA + PIPELINE + f"{MARKER}: 1\n",
        SCHEMA + PIPELINE + f"checks:\n  {MARKER}: 1\n",
        SCHEMA + PIPELINE + "checks:\n  123456: 1\n",
        f"- {MARKER}\n",
    ],
    ids=["not_yaml", "only_an_unknown_key", "unknown_nested_key", "number_key", "not_a_mapping"],
)
def test_an_invalid_manifest_with_no_schema_field_names_none(tmp_path: Path, text: str) -> None:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, text)
    stderr = _refused(repo)
    assert "not a valid decoy-ci/v1 manifest." in stderr
    assert "field:" not in stderr


def test_the_reason_shows_with_a_report_file(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, SCHEMA)
    assert "(field: pipelines)" in _refused(repo, "-o", "report.json")


def test_a_valid_manifest_prints_no_reason(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, ci_manifest())
    assert "decoy-ci/v1 manifest" not in ci_check(repo).stderr


@pytest.mark.parametrize(
    "key", ["pipelines[123456]", "pipelines[" + "9" * 5000 + "]", "checks.validation"]
)
def test_a_key_that_looks_like_a_location_is_never_repeated(tmp_path: Path, key: str) -> None:
    repo = make_repo(tmp_path / "repo")
    write(repo, MANIFEST_NAME, SCHEMA + PIPELINE + f'"{key}": 1\n')
    stderr = _refused(repo)
    assert "not a valid decoy-ci/v1 manifest." in stderr
    assert "field:" not in stderr
