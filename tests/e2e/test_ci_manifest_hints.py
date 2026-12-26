"""`decoy ci check` names the manifest it could not read, and never a typed path."""

from __future__ import annotations

from pathlib import Path

from decoy.cli.exit_codes import EXIT_INPUT
from tests.ci_support import MANIFEST_NAME, ci_check, make_repo, run_decoy

MARKER = "zzmarker"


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
