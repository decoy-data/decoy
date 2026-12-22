"""AC1b F1 to F8: every row of the run error text that needs no new class is typed text.

Each case drives the real `decoy run` with the engine call raising, in human and `--json` mode,
under the engine's strict switch. It asserts the exact stderr line, the exact JSON `error`, the
exit code (the same as `exit_code_for` gave before) and that the canary is in no stream and not
in the `--result` file.
"""

from __future__ import annotations

import errno
import json
from pathlib import Path
from unittest import mock

import pytest
from decoy_engine.safe_output import strict_checks
from tests.e2e.integrity._fixtures import blocked_error, write_pipeline
from tests.e2e.test_run_error_arms import _config
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli import exit_codes
from decoy.cli.exit_codes import EXIT_CAPACITY

CANARY = "DECOY_CANARY_F31_9K2M"
runner = CliRunner()


def _invoke(tmp_path: Path, exc: BaseException | None, *flags: str):
    cfg = _config(tmp_path)
    return _invoke_cfg(tmp_path, cfg, exc, *flags)


def _invoke_cfg(tmp_path: Path, cfg: Path, exc: BaseException | None, *flags: str):
    res = tmp_path / "result.json"
    args = ["run", str(cfg), "--result", str(res), *flags]
    with strict_checks(), mock.patch("decoy_engine.run_pipeline", side_effect=exc):
        result = runner.invoke(app, args)
    return result, res


def _both(
    tmp_path: Path, exc: BaseException, expected: str, *, human_line: str | None = None
) -> None:
    """Run in human and `--json` mode; check the text, the canary and the exit code."""
    want = exit_codes.exit_code_for(exc)
    for sub in ("human", "json"):
        (tmp_path / sub).mkdir()
    human, res_h = _invoke(tmp_path / "human", exc)
    assert human.exit_code == want, human.output
    assert f"error: {human_line or expected}" in human.stderr.splitlines()
    as_json, res_j = _invoke(tmp_path / "json", exc, "--json")
    assert as_json.exit_code == want
    assert json.loads(as_json.stdout.strip().splitlines()[0])["error"] == expected
    for stream in (human.stdout, human.stderr, as_json.stdout, as_json.stderr):
        assert CANARY not in stream
    for path in (res_h, res_j):
        if path.exists():
            assert CANARY not in path.read_text(encoding="utf-8")


def test_f1_out_of_memory(tmp_path: Path) -> None:
    _both(
        tmp_path,
        MemoryError(CANARY),
        "the run ran out of memory.",
        human_line="capacity: the run ran out of memory.",
    )


def test_f2_coded_capacity_refusal_labels_only_the_human_line(tmp_path: Path) -> None:
    from decoy_engine import GenerationError, reasons

    # A `ReasonCode` is a `str` subclass; the slot takes an exact `str`.
    code = reasons.runtime.GENERATION_BUDGET_EXCEEDED
    exc = GenerationError(code=code, message=f"needs about 8 GB ({CANARY}).")
    text = f"the job needs more memory than this host has ({code})."
    assert exit_codes.exit_code_for(exc) == EXIT_CAPACITY == 5
    _both(tmp_path, exc, text, human_line=f"capacity: {text}")


def test_f9_an_engine_error_with_declared_text_shows_only_its_label(tmp_path: Path) -> None:
    from decoy_engine import DecoyError
    from decoy_engine.safe_output import SafeText

    # Typed text is not proof that no operand rode in with it, so the raised text never shows.
    exc = DecoyError(SafeText.const("DECOY_CANARY_F31_9K2M rode in with the declared text."))
    _both(tmp_path, exc, "run failed (DecoyError).")


@pytest.mark.parametrize(
    ("number", "reason"),
    [(errno.ENOSPC, "No space left on device"), (9999, "errno 9999")],
)
def test_f3_atomic_write_error(tmp_path: Path, number: int, reason: str) -> None:
    from decoy._atomic import ATOMIC_WRITE_FAILED, AtomicWriteError

    exc = AtomicWriteError(ATOMIC_WRITE_FAILED, number)
    _both(tmp_path, exc, f"{ATOMIC_WRITE_FAILED} ({reason})")


def test_f4_engine_error_with_its_own_code_shows_code_and_registry_summary(
    tmp_path: Path,
) -> None:
    from decoy_engine import GenerationError, reason_adapter, reasons

    exc = GenerationError(code="uniqueness_impossible", message=f"{CANARY} cannot be unique")
    record = reason_adapter.reason_from_exception(exc)
    summary = reasons.get(record.namespace, record.code).summary
    _both(tmp_path, exc, f"uniqueness_impossible: {summary}")


@pytest.mark.parametrize("reason", ["post_scan.ner_blocked", "post_scan.not_a_reason"])
def test_f5_blocked_run_shows_the_registry_summary_or_a_fixed_text(
    tmp_path: Path, reason: str
) -> None:
    from decoy_engine import reasons

    exc = blocked_error(leak=CANARY)
    exc.reason = reason  # type: ignore[attr-defined]
    expected = (
        reasons.get("post_scan", "ner_blocked").summary
        if reason.endswith("ner_blocked")
        else "The post-scan integrity check blocked the run."
    )
    cfg = write_pipeline(tmp_path, notes=True)
    result, _ = _invoke_cfg(tmp_path, cfg, exc, "--json")
    assert result.exit_code == 4, result.output
    assert json.loads(result.stdout.strip().splitlines()[0])["error"] == expected
    assert CANARY not in result.stdout + result.stderr
    human, _ = _invoke_cfg(tmp_path, cfg, exc)
    assert human.exit_code == 4
    assert f"error: {expected}" in " ".join(human.stderr.split())


@pytest.mark.parametrize("flags", [(), ("--json",)])
def test_f6_a_generic_error_shows_the_label_not_the_text(tmp_path: Path, flags: tuple) -> None:
    result, res = _invoke(tmp_path, ValueError(CANARY), *flags)
    assert result.exit_code == exit_codes.EXIT_RUNTIME
    if flags:
        assert (
            json.loads(result.stdout.strip().splitlines()[0])["error"] == "run failed (ValueError)."
        )
    else:
        assert "error: run failed (ValueError)." in result.stderr
    assert CANARY not in result.stdout + result.stderr + res.read_text(encoding="utf-8")


def test_f6_a_class_outside_the_closed_set_reads_exception(tmp_path: Path) -> None:
    class Custom(RuntimeError):
        pass

    result, _ = _invoke(tmp_path, Custom(CANARY), "--json")
    assert json.loads(result.stdout.strip().splitlines()[0])["error"] == "run failed (Exception)."
    assert CANARY not in result.stdout + result.stderr


def test_f7_a_long_typed_text_is_cut_to_the_same_text_as_before(tmp_path: Path) -> None:
    from decoy_engine.safe_output import SafeText

    from decoy.cli.run._vault import _VaultWriteError

    exc = _VaultWriteError(SafeText.const("A" * 600))
    result, _ = _invoke(tmp_path, exc, "--json")
    assert json.loads(result.stdout.strip().splitlines()[0])["error"] == "A" * 500 + "..."


def test_f8_bad_parameter_json_error_is_typed_text_and_exit_2(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    with strict_checks():
        result = runner.invoke(app, ["run", str(cfg), "--json", "--master-key", f"zz{CANARY}"])
    assert result.exit_code == 2
    first = json.loads(result.stdout.strip().splitlines()[0])
    assert first["error"] == (
        "--master-key must be valid hex. Generate one via: "
        "python -c 'import secrets; print(secrets.token_hex(32))'"
    )
    assert CANARY not in result.stdout


def test_f8_interrupted_json_error_is_fixed_and_exit_130(tmp_path: Path) -> None:
    result, _ = _invoke(tmp_path, KeyboardInterrupt(), "--json")
    assert result.exit_code == 130
    first = json.loads(result.stdout.strip().splitlines()[0])
    assert first["error"] == "interrupted"


def test_f10_a_failing_family_import_does_not_lose_the_failure_document(tmp_path: Path) -> None:
    """Classifying a live exception imports nothing, so a native load failure cannot escape."""
    from decoy.cli.run._error_text import engine_text as _engine_text

    broken = mock.patch(
        "decoy_engine.reason_adapter.registered_families", side_effect=OSError("native load")
    )
    with broken:
        assert _engine_text(ValueError("input")) is None
        result, res = _invoke(tmp_path, ValueError(CANARY), "--json")
    assert result.exit_code == exit_codes.EXIT_RUNTIME
    assert json.loads(result.stdout.strip().splitlines()[0])["error"] == "run failed (ValueError)."
    assert res.exists()


def test_f11_the_parameter_fallback_sentence_is_one_text() -> None:
    from decoy.cli.run._context import ParameterRefusal, parameter_fallback_text

    assert str(parameter_fallback_text()) == "invalid command-line parameter."
    assert ParameterRefusal(CANARY, param="master_key").message == "invalid command-line parameter."


def test_f12_a_layout_refusal_shows_its_code_and_message_once(tmp_path: Path) -> None:
    from decoy.cli.io import PIPELINE_NAME_INVALID

    exc = PIPELINE_NAME_INVALID.error(name=f"s3://user:{CANARY}@host/key")
    expected = f"{exc.code}: {exc.message}"
    assert expected.count(exc.code) == 1
    assert "not a valid pipeline name" in expected
    _both(tmp_path, exc, expected)
