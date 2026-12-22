"""AC3b-3: run, demo, config, source refusals and the preflight message print typed text.

Rules consulted: universal, development-loop, risk-and-exceptions, testing, cross-cutting-concerns.

Each case injects a marker where the code used to copy exception text (a config problem's
message, the run error arm's `fixed_text` and layout reads, the value-free replacement, the SMTP
port parser, the telemetry settings error, demo's catch-all, tokenize's source refusal) and checks
the refusal itself as well as the command's streams, so a restored producer copy cannot hide
behind a clean consumer. A control keeps the ordinary typed sentence for each case.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF

CANARY = "DECOY_CANARY_F31_AC3B3"
CODE = "layout.project_not_found"
runner = CliRunner()


def _config(tmp_path: Path, *, tokenize: bool = False) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"customer_id": ["1", "2"], "email": ["a@x.com", "b@x.com"]}).to_csv(
        src, index=False
    )
    email = (
        {"name": "email", "strategy": "tokenize", "namespace": "people.email"}
        if tokenize
        else {"name": "email", "strategy": "redact"}
    )
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [{"name": "customer_id", "strategy": "passthrough"}, email],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


def _run_failing(tmp_path: Path, exc: BaseException, *flags: str):
    cfg = _config(tmp_path)
    with mock.patch("decoy_engine.run_pipeline", side_effect=exc):
        return runner.invoke(app, ["run", str(cfg), *flags])


def _error_text(tmp_path: Path, exc: BaseException) -> tuple[str, str]:
    """The `error` member of the JSON run document and the human error line, for `exc`."""
    as_json = _run_failing(tmp_path, exc, "--json")
    human = _run_failing(tmp_path, exc)
    _clean(as_json, human)
    body = json.loads(as_json.stdout.strip().splitlines()[0])
    return body["error"], " ".join(human.stderr.split())


# --- config: `config_refusal` never reads the problem's plain message ---------------------------


def _untyped_config_error():
    from decoy._config_file import ConfigFileError

    return ConfigFileError("yaml.parse_error", CANARY)


def test_config_refusal_with_untyped_message_shows_a_fixed_sentence() -> None:
    """Mutation: read `exc.message` in the fallback of `config_refusal`."""
    from decoy._config_file import config_refusal

    refusal = config_refusal(_untyped_config_error())
    assert CANARY not in str(refusal["message"])
    assert str(refusal["message"]) and refusal["code"] == "yaml.parse_error"


def test_config_refusal_without_the_engine_shows_a_fixed_sentence() -> None:
    """Mutation: read `exc.message` when the typed builder cannot load the engine."""
    from decoy._config_file import ConfigFileError, config_refusal

    with mock.patch("decoy._config_file._typed_refusal", side_effect=ImportError):
        untyped = config_refusal(_untyped_config_error())
        typed = config_refusal(
            ConfigFileError("yaml.parse_error", CANARY, safe=lambda: pytest.fail("not called"))
        )
    for refusal in (untyped, typed):
        assert CANARY not in str(refusal["message"])
        assert str(refusal["message"]) and refusal["code"] == "yaml.parse_error"


def test_a_command_prints_the_fixed_sentence_for_an_untyped_config_message(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    with mock.patch("decoy.cli.preflight.load_config_mapping", side_effect=_untyped_config_error()):
        as_json, human = _both(["validate", "preflight", str(cfg)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert "yaml.parse_error" in as_json.stdout


def test_a_compiler_diagnostic_is_typed_where_the_problem_is_built(tmp_path: Path) -> None:
    """Control for the producer: a `.decoy` problem carries typed text and keeps its place."""
    from decoy._config_file import ConfigFileError, config_refusal, load_pipeline

    program = tmp_path / "broken.decoy"
    program.write_text("@@ not a program @@\n", encoding="utf-8")
    with pytest.raises(ConfigFileError) as caught:
        load_pipeline(program)
    lead = caught.value.problems[0]
    assert lead.safe is not None
    message = config_refusal(caught.value)["message"]
    assert type(message).__name__ == "SafeText"
    assert str(message).startswith("line 1")
    assert lead.code.startswith("lang.")


# --- source refusals: tokenize ----------------------------------------------------------------


def _source_refusal():
    from decoy_engine import PipelineValidationError, reasons

    code = reasons.config.SOURCE_FILE_FILE_NOT_FOUND
    return PipelineValidationError(f"{code}: {CANARY}", code=code), str(code)


def test_tokenize_source_refusal_shows_the_engine_text_not_the_exception(tmp_path: Path) -> None:
    """Mutation: print `str(exc)` in `refusal_message`."""
    exc, code = _source_refusal()
    cfg = _config(tmp_path, tokenize=True)
    argv = ["tokenize", str(cfg), "--vault", str(tmp_path / "v.db")]
    with mock.patch("decoy_engine.run_pipeline", side_effect=exc):
        as_json, human = _both(argv)
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["code"] == code
    assert code not in body["error"]
    assert human.stderr.count(code) == 1


def test_tokenize_with_a_missing_source_file_still_explains_what_failed(tmp_path: Path) -> None:
    """Control: a real refusal of a declared source."""
    cfg = _config(tmp_path, tokenize=True)
    (tmp_path / "in.csv").unlink()
    argv = ["tokenize", str(cfg), "--vault", str(tmp_path / "v.db")]
    as_json, human = _both(argv)
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    body = json.loads(as_json.stdout)
    assert body["code"] and len(body["error"].split()) > 3
    assert str(tmp_path / "in.csv") not in as_json.stdout + human.stderr


# --- demo ---------------------------------------------------------------------------------------


def test_demo_unexpected_failure_shows_the_label_not_the_exception(tmp_path: Path) -> None:
    """Mutation: print `str(exc)` in the catch-all of `_demo`."""
    argv = ["demo", "--dir", str(tmp_path / "d")]
    with mock.patch("decoy.cli.demo._run_single_demo", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(argv)
    assert as_json.exit_code == human.exit_code == 3
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["error"] == "RuntimeError"
    assert " ".join(human.stderr.split()).startswith("error: RuntimeError")


def test_demo_error_text_stays_inside_the_length_budget(tmp_path: Path) -> None:
    argv = ["demo", "--dir", str(tmp_path / "d"), "--json"]
    with mock.patch("decoy.cli.demo._run_single_demo", side_effect=RuntimeError(CANARY * 60)):
        result = runner.invoke(app, argv)
    _clean(result)
    assert len(json.loads(result.stdout)["error"]) <= 503


def test_demo_coded_refusal_keeps_its_typed_text(tmp_path: Path) -> None:
    """Control: a declared-table refusal goes through the typed arm."""
    from decoy.cli.io import TargetTableMissingError

    argv = ["demo", "--dir", str(tmp_path / "d")]
    with mock.patch(
        "decoy.cli.demo._run_single_demo", side_effect=TargetTableMissingError(["people"])
    ):
        as_json, human = _both(argv)
    assert as_json.exit_code == human.exit_code == 3
    body = json.loads(as_json.stdout)
    assert body["code"] == "target.table_missing"
    assert "the engine did not return a declared target table: people" in body["error"]


# --- run: the coded layout line -----------------------------------------------------------------


def test_run_layout_error_without_stored_text_shows_the_code_and_label(tmp_path: Path) -> None:
    """Mutation: print `f"{exc.code}: {exc.message}"` for a bare `LayoutError`."""
    from decoy.cli.io import LayoutError

    error, human = _error_text(tmp_path, LayoutError(CODE, CANARY))
    assert error == f"{CODE}: LayoutError"
    assert human.startswith(f"error: {CODE}: LayoutError")


def test_run_layout_error_with_a_descriptor_keeps_its_authored_sentence(tmp_path: Path) -> None:
    """Control: the descriptor's typed text, behind its code."""
    from decoy.cli.io import OUTPUT_DIR_UNUSABLE

    error, _ = _error_text(tmp_path, OUTPUT_DIR_UNUSABLE.error())
    sentence = str(OUTPUT_DIR_UNUSABLE.typed())
    assert error == f"{OUTPUT_DIR_UNUSABLE.code}: {sentence}"


# --- run: the producer-owned guidance, by class ---------------------------------------------


def test_run_untyped_cli_refusal_shows_the_closed_label(tmp_path: Path) -> None:
    """Mutation: show `str(exc)` for any class in the fixed-text list."""
    from decoy.cli.gate import PreRunCheckError

    refusal = PreRunCheckError(
        CANARY, exit_code=1, error_kind="validation", code=None, extra=None, messages=[]
    )
    error, human = _error_text(tmp_path, refusal)
    assert error.startswith("run failed (") and error.endswith(").")
    assert human.startswith("error: run failed (")


def test_run_typed_cli_refusal_keeps_its_text(tmp_path: Path) -> None:
    """Control: a class that carries typed text shows it."""
    from decoy_engine.safe_output import SafeText

    from decoy.cli.run._context import UsageRefusal

    exc = UsageRefusal(SafeText.const("the preview needs a larger --rows value."))
    error, _ = _error_text(tmp_path, exc)
    assert error == "the preview needs a larger --rows value."


def test_run_missing_extra_keeps_the_registered_extra_and_install_command(tmp_path: Path) -> None:
    """Mutation: show a generic label, or the raw message, for `MissingExtraError`."""
    from decoy.cli.extras import MissingExtraError, install_line

    for exc in (
        MissingExtraError(CANARY, extra="cloud"),
        ModuleNotFoundError("No module named 'boto3'", name="boto3"),
    ):
        error, human = _error_text(tmp_path, exc)
        assert install_line("cloud") in error and install_line("cloud") in human
        assert "missing_extra" in error


def test_run_missing_extra_json_keeps_its_machine_members(tmp_path: Path) -> None:
    from decoy.cli.extras import MissingExtraError

    result = _run_failing(tmp_path, MissingExtraError(CANARY, extra="geo"), "--json")
    _clean(result)
    body = json.loads(result.stdout.strip().splitlines()[0])
    assert (body["error_kind"], body["extra"]) == ("missing_extra", "geo")
    assert "pip install decoy-cli[geo]" in body["error"]


def test_run_config_file_error_shows_a_fixed_sentence_or_its_typed_text(tmp_path: Path) -> None:
    """Mutation: show `str(exc)` for `ConfigFileError`."""
    from decoy_engine.safe_output import SafeText

    from decoy._config_file import ConfigFileError

    untyped, _ = _error_text(tmp_path, ConfigFileError("yaml.parse_error", CANARY))
    assert untyped and not untyped.startswith("run failed")
    typed = ConfigFileError(
        "yaml.empty",
        "Pipeline YAML is empty.",
        safe=lambda: SafeText.const("Pipeline YAML is empty."),
    )
    assert _error_text(tmp_path, typed)[0] == "Pipeline YAML is empty."


# --- run: the value-free replacement -----------------------------------------------------------


def _chained(code: str, message: str):
    from decoy_engine import ExecutionError

    try:
        try:
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, CANARY)
        except UnicodeDecodeError as decoder:
            raise ExecutionError(code=code, message=message) from decoder
    except ExecutionError as caught:
        return caught


def test_value_free_replacement_has_the_fixed_message_and_no_chain() -> None:
    """The replacement holds the registry text of its code, with no chain."""
    from decoy_engine import ExecutionError, reasons

    from decoy.cli.run._value_free import value_free_error

    code = reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE
    original = _chained(code, CANARY)
    replacement = value_free_error(original)
    assert replacement is not None and replacement is not original
    assert replacement.message == ExecutionError(code=code).message
    assert replacement.code == code
    assert replacement.__cause__ is None and replacement.__context__ is None
    assert CANARY not in str(replacement)


def test_value_free_controls_keep_other_codes_and_memory_failures() -> None:
    from decoy_engine import ExecutionError

    from decoy.cli.run._value_free import value_free_error

    other = ExecutionError(code="out_of_core_insufficient_memory", message=CANARY)
    assert value_free_error(other) is None
    assert value_free_error(MemoryError()) is None


def test_run_with_a_marked_cell_error_prints_the_fixed_words_without_a_trace(
    tmp_path: Path,
) -> None:
    from decoy_engine import reasons

    code = reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE
    as_json = _run_failing(tmp_path, _chained(code, CANARY), "--json")
    verbose = _run_failing(tmp_path, _chained(code, CANARY), "--verbose")
    _clean(as_json, verbose)
    assert json.loads(as_json.stdout.strip().splitlines()[0])["error"] != ""
    assert "Traceback" not in verbose.stderr


# --- side channels ---------------------------------------------------------------------------


def test_smtp_port_failure_is_the_fixed_setting_sentence() -> None:
    """Mutation: return `str(exc)` from `_smtp_port`."""
    from decoy._env_flags import env_int
    from decoy.cli.run._notify import _smtp_port

    with mock.patch("decoy.cli.run._notify.env_int", side_effect=ValueError(CANARY)):
        port, problem = _smtp_port()
    assert port == 587
    assert problem == "DECOY_NOTIFY_SMTP_PORT must be a whole number."
    with mock.patch.dict("os.environ", {"DECOY_NOTIFY_SMTP_PORT": CANARY}):
        with pytest.raises(ValueError) as real:
            env_int("DECOY_NOTIFY_SMTP_PORT", 587)
        assert _smtp_port() == (587, str(real.value))


def test_smtp_port_unset_keeps_the_default() -> None:
    from decoy.cli.run._notify import _smtp_port

    with mock.patch.dict("os.environ", {"DECOY_NOTIFY_SMTP_PORT": ""}):
        assert _smtp_port() == (587, None)


def _otel_run(tmp_path: Path, failure: BaseException | None, *flags: str):
    pytest.importorskip("opentelemetry")
    cfg = _config(tmp_path)
    argv = ["run", str(cfg), "--otel-endpoint", "http://127.0.0.1:9/v1/traces", *flags]
    if failure is None:
        return runner.invoke(app, argv)
    with mock.patch("decoy.telemetry.configure", side_effect=failure):
        return runner.invoke(app, argv)


def test_untyped_telemetry_settings_error_shows_a_fixed_actionable_sentence(
    tmp_path: Path,
) -> None:
    """Mutation: pass `str(exc)` of the settings error into the usage error."""
    pytest.importorskip("opentelemetry")
    from decoy.telemetry import OtelSettingsError

    as_json = _otel_run(tmp_path, OtelSettingsError(CANARY), "--json")
    human = _otel_run(tmp_path, OtelSettingsError(CANARY))
    _clean(as_json, human)
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    error = json.loads(as_json.stdout.strip().splitlines()[0])["error"]
    assert "--otel-endpoint" in error or "DECOY_OTEL" in error


def test_typed_telemetry_settings_error_keeps_its_normal_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: a real header refusal names the setting and the entry, never the value."""
    monkeypatch.setenv("DECOY_OTEL_HEADERS", CANARY)
    as_json = _otel_run(tmp_path, None, "--json")
    human = _otel_run(tmp_path, None)
    _clean(as_json, human)
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    error = json.loads(as_json.stdout.strip().splitlines()[0])["error"]
    assert error == "DECOY_OTEL_HEADERS: entry 1 is not a name=value pair"


def test_typed_telemetry_endpoint_error_keeps_its_normal_message(tmp_path: Path) -> None:
    pytest.importorskip("opentelemetry")
    cfg = _config(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--otel-endpoint", f"ftp://{CANARY}/x", "--json"])
    _clean(result)
    assert result.exit_code == EXIT_INPUT
    error = json.loads(result.stdout.strip().splitlines()[0])["error"]
    assert error == "--otel-endpoint: must be an http:// or https:// URL with a host"


def test_empty_telemetry_flag_keeps_its_sentence(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--otel-endpoint", " ", "--json"])
    assert result.exit_code == EXIT_INPUT
    error = json.loads(result.stdout.strip().splitlines()[0])["error"]
    assert error == "--otel-endpoint is empty; give an OTLP/HTTP traces URL"


# --- preflight: the source check names no path ---------------------------------------------------


def test_preflight_not_regular_source_names_no_path(tmp_path: Path) -> None:
    """Mutation: put the path slot back in `source_not_regular`."""
    cfg = _config(tmp_path)
    folder = tmp_path / CANARY
    folder.mkdir()
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["sources"]["customers"]["path"] = str(folder)
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    as_json, human = _both(["validate", "preflight", str(cfg)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    checks = json.loads(as_json.stdout)["checks"]
    (check,) = [c for c in checks if c["name"] == "source.customers.is_file"]
    assert check["message"] == "Source path is not a regular file."
    assert check["location"] == "sources.customers.path"
    assert "Source path is not a regular file." in " ".join(human.stderr.split())
