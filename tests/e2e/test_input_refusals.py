"""Regressions: a file the command line names that is not usable exits 1, one JSON object.

The general rule is pinned by `tests/sentry/cli_text/test_parameter_exit_matrix.py`; these are the
specific commands that exited 2, printing a URL credential or printing nothing under
`--json`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


def test_scan_of_a_missing_file_exits_input(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(tmp_path / "missing.csv"), "--has-header"])
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


def test_report_show_of_a_folder_exits_input(tmp_path: Path) -> None:
    result = runner.invoke(app, ["report", "show", str(tmp_path)])
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a non-root POSIX user")
def test_fit_of_an_unreadable_file_exits_input(tmp_path: Path) -> None:
    locked = tmp_path / "locked.csv"
    locked.write_text("a\n1\n", encoding="utf-8")
    locked.chmod(0)
    try:
        result = runner.invoke(app, ["fit", "--has-header", str(locked)])
    finally:
        locked.chmod(0o600)
    assert result.exit_code == 1, result.output
    assert "Usage:" not in result.output


def test_a_url_credential_is_not_echoed(tmp_path: Path) -> None:
    url = "https://user:MARKER_SECRET_9@example.invalid/p.yaml"
    for argv in (["fit", "--has-header", url], ["run", url]):
        result = runner.invoke(app, argv)
        assert result.exit_code == 1, result.output
        assert "MARKER_SECRET_9" not in result.output


def test_fit_of_a_missing_file_under_json_prints_one_error_object(tmp_path: Path) -> None:
    result = runner.invoke(app, ["fit", "--has-header", str(tmp_path / "missing.csv"), "--json"])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert (doc["command"], doc["status"], doc["code"]) == (
        "fit",
        "--has-header",
        "error",
        "layout.input_missing",
    )


def test_an_empty_key_label_with_a_valid_env_key_is_a_usage_error(tmp_path: Path) -> None:
    cfg = tmp_path / "p.yaml"
    cfg.write_text("version: 2\nsources: {}\ntables: []\ntargets: {}\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["run", str(cfg), "--key-label", "", "--json"],
        env={"DECOY_MASTER_KEY": "ab" * 32},
    )
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)["result"]["exit_code"] == 2


REPO_ROOT = Path(__file__).resolve().parents[2]
VALID_KEY = "ab" * 32


def _generation_pipeline(tmp_path: Path) -> tuple[Path, Path]:
    out = tmp_path / "o.csv"
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text(
        "version: 2\nglobal_settings: {seed: 1}\nsources: {}\ntables:\n"
        "  - name: t\n    row_count: 2\n    generate_columns:\n"
        "      - {name: a, type: faker, faker_type: first_name}\n"
        f"targets:\n  t: {{type: file, format: csv, path: {out}}}\n",
        encoding="utf-8",
    )
    return cfg, out


@pytest.mark.parametrize(
    "env", [{}, {"DECOY_MASTER_KEY": VALID_KEY}], ids=["no env key", "env key"]
)
def test_an_explicitly_empty_master_key_is_refused_not_unkeyed(
    tmp_path: Path, env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    cfg, out = _generation_pipeline(tmp_path)
    result = runner.invoke(
        app, ["run", str(cfg), "--master-key", "", "--key-label", "k", "--json"], env=env
    )
    assert result.exit_code == 2, result.output
    assert not out.exists(), "an empty key must refuse before any generation"


def test_fit_of_a_missing_file_names_fit_under_a_module_launch(tmp_path: Path) -> None:
    """`python -m decoy` makes Click's program name `python -m decoy`; the command stays `fit`."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "decoy",
            "fit",
            "--has-header",
            str(tmp_path / "gone.csv"),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        cwd=str(tmp_path),
    )
    assert proc.returncode == 1, proc.stderr[-300:]
    assert json.loads(proc.stdout)["command"] == "fit"


def test_fit_of_a_missing_file_names_fit_under_the_console_script_name(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["fit", "--has-header", str(tmp_path / "gone.csv"), "--json"], prog_name="decoy"
    )
    assert json.loads(result.stdout)["command"] == "fit"
    result = runner.invoke(
        app,
        ["fit", "--has-header", str(tmp_path / "gone.csv"), "--json"],
        prog_name="python -m decoy",
    )
    assert json.loads(result.stdout)["command"] == "fit"


@pytest.mark.parametrize("command", ["fmt", "convert"])
def test_fmt_and_convert_of_a_missing_file_exit_input(tmp_path: Path, command: str) -> None:
    argv = [command, str(tmp_path / "gone.decoy"), "--json"]
    if command == "convert":
        argv += ["-o", str(tmp_path / "out.yaml")]
    result = runner.invoke(app, argv)
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert (doc["command"], doc["code"]) == (command, "layout.input_missing")


def test_a_url_credential_in_the_ci_manifest_argument_is_not_echoed() -> None:
    url = "https://user:MARKER_CI_SECRET_7@example.invalid/ci.yaml"
    result = runner.invoke(app, ["ci", "check", url])
    assert "MARKER_CI_SECRET_7" not in result.output
    assert "MARKER_CI_SECRET_7" not in result.stdout


# Every spelling of a locator with a credential that has slipped through, plus the plain
# forms. The echo rule (`decoy.safe_url.echoable_operand`) shows only an operand that exists on disk,
# so none of these may show; the marker is the password.
HOSTILE = [
    "https://svc:MARKER_PW@host.invalid/x.yaml",
    "./https://svc:MARKER_PW@host.invalid/x.yaml",
    "./ //svc:MARKER_PW@host.invalid/x",
    "https://svc:\nMARKER_PW@host.invalid/x",
    "//svc:MARKER_PW@host.invalid/x",
    "https://hooks.invalid/services/T/B/MARKER_PW",
    "https:/hooks.invalid/services/T/B/MARKER_PW",
    "s3:MARKER_PW/x",
    "\\/MARKER_PW/x",
    "\\\\host\\share\\MARKER_PW",
    "host=db.internal user=ci password=MARKER_PW",
    "//hooks.invalid/services/T/B/MARKER_PW",
    "ghp_MARKER_PW",
]


@pytest.mark.parametrize("operand", HOSTILE)
def test_the_ci_manifest_hint_never_shows_a_credential(operand: str) -> None:
    result = runner.invoke(app, ["ci", "check", operand])
    assert "MARKER_PW" not in result.output
    assert "MARKER_PW" not in result.stdout
    assert "could not read the CI manifest" in result.output


def test_the_ci_manifest_hint_hides_an_existing_path_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ci.yaml").mkdir()  # exists, but cannot be read as a file
    result = runner.invoke(app, ["ci", "check", "ci.yaml"])
    assert "could not read the CI manifest (a location, not shown). Create it" in result.output


@pytest.mark.parametrize("operand", ["C:/data.csv", "plain/dir/ci.yaml", "ci.yaml"])
def test_the_ci_manifest_hint_hides_a_missing_path(
    operand: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["ci", "check", operand])
    assert "could not read the CI manifest (a location, not shown). Create it" in result.output
    assert operand not in result.output


@pytest.mark.parametrize("command", ["path", "fsck"])
@pytest.mark.parametrize("operand", HOSTILE)
def test_a_library_root_never_shows_a_credential(
    command: str, operand: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    result = runner.invoke(app, ["library", command, "--library", operand])
    assert "MARKER_PW" not in result.output
    assert "MARKER_PW" not in result.stdout
    # The command either prints its root line (the operand hidden) or refuses the root itself.
    line = "root:" if command == "path" else "library:"
    assert line in result.output or "error" in result.output.lower()
    if line in result.output:
        assert f"{line} (a location, not shown)" in " ".join(result.output.split())


@pytest.mark.parametrize("command", ["path", "fsck"])
def test_a_library_root_shows_an_existing_folder_unchanged(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    lib = tmp_path / "lib"
    lib.mkdir()
    result = runner.invoke(app, ["library", command, "--library", str(lib)])
    assert str(lib) in result.output


@pytest.mark.parametrize("command", ["path", "fsck"])
def test_a_library_root_hides_a_missing_folder(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    lib = tmp_path / "not-yet"
    result = runner.invoke(app, ["library", command, "--library", str(lib)])
    assert str(lib) not in result.output


@pytest.mark.parametrize("operand", HOSTILE)
def test_an_input_refusal_never_shows_a_credential(operand: str, tmp_path: Path) -> None:
    result = runner.invoke(app, ["fit", "--has-header", operand, "--json"])
    assert "MARKER_PW" not in result.output
    assert json.loads(result.stdout)["status"] == "error"


@pytest.mark.parametrize("key", ["", "zz"], ids=["empty", "bad hex"])
def test_run_all_refuses_a_bad_master_key_before_any_child(
    key: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    project = tmp_path / "proj"
    cfg, out = _generation_pipeline(tmp_path)
    (project / "pipelines" / "one").mkdir(parents=True)
    (project / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    (project / "pipelines" / "one" / "pipeline.yaml").write_text(
        cfg.read_text(encoding="utf-8"), encoding="utf-8"
    )
    result = runner.invoke(
        app,
        ["--project", str(project), "run", "--all", "--master-key", key, "--key-label", "k"],
    )
    assert result.exit_code == 2, result.output
    assert not out.exists(), "no child may generate"


@pytest.mark.parametrize("command", ["validate", "fit"])
def test_a_bare_credential_outside_a_project_is_not_echoed_in_json(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    result = runner.invoke(app, [command, "ghp_MARKER_PW", "--json"])
    assert "MARKER_PW" not in result.output
    assert "MARKER_PW" not in result.stdout
    assert json.loads(result.stdout)["status"] == "error"


def test_an_existing_input_path_is_not_echoed_in_a_refusal(tmp_path: Path) -> None:
    folder = tmp_path / "a-folder"
    folder.mkdir()
    result = runner.invoke(app, ["fit", "--has-header", str(folder), "--json"])
    assert str(folder) not in result.output
    assert json.loads(result.stdout)["status"] == "error"


@pytest.mark.parametrize("command", ["validate", "fit"])
def test_a_bare_credential_is_not_echoed_without_json(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    outside = runner.invoke(app, [command, "ghp_MARKER_PW"])
    assert "MARKER_PW" not in outside.output
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    member = tmp_path / "pipelines" / "orders_mask"
    member.mkdir(parents=True)
    (member / "pipeline.yaml").write_text("name: orders_mask\n", encoding="utf-8")
    inside = runner.invoke(app, [command, "ghp_MARKER_PW"])
    assert "MARKER_PW" not in inside.output
    assert inside.exit_code != 0
    if command == "validate":  # `fit` takes a data file, not a pipeline name
        near = runner.invoke(app, [command, "orders_mas"])
        assert "orders_mask" in near.output
        assert "orders_mas " not in near.output
    bad = runner.invoke(app, [command, "ghp MARKER_PW"])
    assert "MARKER_PW" not in bad.output
