"""F31 AC1h S6: ci refusals, the crash writer, the demo hint and the report target are typed text.

Also the V1 blocker folded in: `decoy list` and `decoy show` never echo the operand a user typed
(a secret or a credential URL) into stderr, stdout or any JSON member. Each refusal path is run
with a canary operand in both output modes.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._atomic import AtomicWriteError
from decoy._safe_messages import FallbackText, fallback_text
from decoy.cli import ci
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.io._placement import ReportTarget
from decoy.ui.output import emit_crash_text
from tests.child_env import child_env

CANARY = "DECOY_CANARY_F31_S6"
SECRET = f"{CANARY}_SECRET"
URL = f"postgresql://user:{CANARY}_PW@localhost/db"
runner = CliRunner()


# ---- Part B: the rejected operand never comes back ---------------------------------------------

REFUSALS = [
    ["show", "schema", SECRET],
    ["show", "schema", URL],
    ["list", SECRET],
    ["list", URL],
    ["show", SECRET],
    ["show", URL],
    ["show", "strategy", SECRET],
    ["show", "strategy", URL],
    ["show", "provider", SECRET],
    ["show", "provider", URL],
    ["show", "template", SECRET],
    ["show", "template", URL],
]


@pytest.mark.parametrize("argv", REFUSALS, ids=lambda a: " ".join(a[:-1]) + f" {a[-1][-6:]}")
def test_a_refused_operand_is_in_no_stream_and_no_json_member(argv: list[str]) -> None:
    human = runner.invoke(app, argv)
    as_json = runner.invoke(app, [*argv, "--json"])
    for result in (human, as_json):
        assert result.exit_code == EXIT_INPUT, result.output
        everything = result.stdout + result.stderr
        assert CANARY not in everything, everything
        assert "localhost/db" not in everything
    document = json.loads(as_json.stdout)
    assert document["status"] == "error"
    assert "kind" not in document and "name" not in document
    assert CANARY not in json.dumps(document)


def test_the_usage_text_is_fixed_and_the_suggestions_come_from_the_registry() -> None:
    kind = runner.invoke(app, ["list", "strategy"])
    assert "unknown kind" in kind.stderr
    assert "decoy list strategies" in kind.stderr
    schema = runner.invoke(app, ["show", "schema", SECRET])
    assert "`show schema` takes no NAME; use `show schema [--output FILE]`." in schema.stderr
    template = json.loads(runner.invoke(app, ["show", "template", "hipaaa", "--json"]).stdout)
    assert template["did_you_mean"] == "hipaa"
    assert template["error"] == "unknown template"
    strategy = json.loads(runner.invoke(app, ["show", "strategy", SECRET, "--json"]).stdout)
    assert strategy["error"] == "unknown strategy"
    assert strategy["known"] and all(CANARY not in k for k in strategy["known"])
    provider = json.loads(runner.invoke(app, ["show", "provider", SECRET, "--json"]).stdout)
    assert provider["error"] == "unknown provider"


# ---- ci: _refuse is typed and checked ---------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "words"),
    [
        ("../outside.json", "an output path must be inside the repository"),
        ("missing_dir/out.json", "the output directory does not exist"),
    ],
)
def test_ci_target_refusals_print_their_fixed_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    words: str,
) -> None:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    monkeypatch.chdir(root)
    with pytest.raises(typer.Exit) as raised:
        ci._safe_target(target, root)
    assert raised.value.exit_code == EXIT_INPUT
    assert capsys.readouterr().err == f"error: {words}\n"


def test_ci_symlink_target_refusal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (root / "real.json").write_text("{}", encoding="utf-8")
    (root / "link.json").symlink_to(root / "real.json")
    with pytest.raises(typer.Exit):
        ci._safe_target(str(root / "link.json"), root)
    assert capsys.readouterr().err == (
        "error: an output path must be a regular file, not a symlink\n"
    )


@pytest.mark.plain_sink_text
def test_ci_refuse_writes_a_fixed_label_for_plain_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with_plain = ci._refuse("plain")  # type: ignore[arg-type]
    assert with_plain.exit_code == EXIT_INPUT
    err = capsys.readouterr().err
    assert "plain" not in err and err == "error: Operation failed.\n"


# ---- the report target keeps typed text; a refused path is left out ------------------------------


def test_a_report_target_error_is_typed_and_never_names_the_path(tmp_path: Path) -> None:
    from decoy_engine.safe_output import SafeText

    target = ReportTarget(tmp_path / "r.json", False)
    with target.recording():
        raise AtomicWriteError("atomic_write_failed", errno.ENOSPC)
    assert type(target.error) is SafeText
    assert str(target.error) == (
        "could not write the report: atomic_write_failed (No space left on device)"
    )
    assert "r.json" not in str(target.error)


def test_a_report_target_error_leaves_out_a_url_path() -> None:
    target = ReportTarget(Path(URL), False)
    with target.recording():
        raise AtomicWriteError("atomic_write_failed", errno.ENOSPC)
    assert str(target.error) == (
        "could not write the report: atomic_write_failed (No space left on device)"
    )
    assert CANARY not in str(target.error)


# ---- the crash writer, with the engine up and with its import made to fail ------------------------

_CRASH_SHIM = (
    "{block}"
    "import decoy.cli.schema as m\n"
    "def boom(*a, **k):\n"
    "    raise RuntimeError('zz_row_canary')\n"
    "m.emit_json = boom\n"
    "m.emit_json_document = boom\n"
)
_BLOCK = 'import sys\nsys.modules["decoy_engine"] = None\n'
_ENTRY = ["-c", "import sys; from decoy.__main__ import app; sys.exit(app())"]
_HINT = "  hint: rerun with --verbose for the full traceback.\n"


def _crash(tmp_path: Path, *, engine: bool, args: list[str]) -> subprocess.CompletedProcess[str]:
    (tmp_path / "sitecustomize.py").write_text(
        _CRASH_SHIM.format(block="" if engine else _BLOCK), encoding="utf-8"
    )
    env = child_env({k: v for k, v in os.environ.items() if k != "DECOY_DEBUG"})
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), env.get("PYTHONPATH", "")])
    return subprocess.run(
        [sys.executable, *_ENTRY, "--no-update-check", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_a_crash_with_the_engine_up_names_the_class(tmp_path: Path) -> None:
    done = _crash(tmp_path, engine=True, args=["schema", "--json"])
    assert done.returncode == EXIT_RUNTIME
    document = json.loads(done.stdout)
    assert document["error"] == "internal error (RuntimeError)"
    assert document["code"] == "internal_error"
    assert done.stderr == f"error: internal error (RuntimeError)\n{_HINT}"
    assert "zz_row_canary" not in done.stdout + done.stderr


def test_a_crash_with_the_engine_import_failing_writes_fixed_text(tmp_path: Path) -> None:
    done = _crash(tmp_path, engine=False, args=["schema", "--json"])
    assert done.returncode == EXIT_RUNTIME
    document = json.loads(done.stdout)
    assert document["error"] == "internal error."
    assert document["code"] == "internal_error"
    assert document["status"] == "error"
    assert done.stderr == f"error: internal error.\n{_HINT}"


@pytest.mark.plain_sink_text
def test_the_crash_writer_replaces_plain_text_with_a_fixed_label(
    capsys: pytest.CaptureFixture[str],
) -> None:
    good = fallback_text("fixed")
    assert type(good) is FallbackText
    emit_crash_text(good, hint=good)
    assert capsys.readouterr().err == "error: fixed\n  hint: fixed\n"
    emit_crash_text("plain", hint="plain")  # type: ignore[arg-type]
    err = capsys.readouterr().err
    assert "plain" not in err
    assert err.count("Operation failed.") == 2


# ---- two input refusals stay input refusals when the engine cannot load ------------------------

_NO_ENGINE = (
    "import sys\n"
    'sys.modules["decoy_engine"] = None\n'
    "from decoy.__main__ import app\n"
    "sys.exit(app())\n"
)


def _no_engine(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = child_env({k: v for k, v in os.environ.items() if k != "DECOY_DEBUG"})
    return subprocess.run(
        [sys.executable, "-c", _NO_ENGINE, "--no-update-check", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )


def test_ci_check_with_a_missing_manifest_still_reports_without_the_engine(
    tmp_path: Path,
) -> None:
    done = _no_engine(tmp_path, "ci", "check", "absent.yaml")
    assert done.returncode == EXIT_INPUT, done.stderr
    assert "ci.manifest_unreadable" in done.stdout


def test_show_schema_with_a_name_is_an_input_refusal_without_the_engine(tmp_path: Path) -> None:
    done = _no_engine(tmp_path, "show", "schema", SECRET, "--json")
    assert done.returncode == EXIT_INPUT, done.stderr
    document = json.loads(done.stdout)
    assert document["error"].startswith("`show schema` takes no NAME")
    assert CANARY not in done.stdout + done.stderr
