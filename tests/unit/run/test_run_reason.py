"""The code a notification and a trace give for a refused or failed run."""

from __future__ import annotations

import pytest
from decoy_engine.safe_output import SafeText

from decoy._native_gate import NativeGateError
from decoy.cli.gate import PreRunCheckError
from decoy.cli.run._context import DeliveryRefusal
from decoy.cli.run._notify import run_reason


def _refusal(summary_code: str) -> PreRunCheckError:
    return PreRunCheckError(
        SafeText.const("refused"),
        exit_code=1,
        error_kind="validation",
        code=None,
        extra=None,
        messages=[],
        summary_code=summary_code,
    )


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            DeliveryRefusal(SafeText.const("nothing"), code="publication_failed"),
            ("publication_failed", "decoy.publication_failed"),
        ),
        (
            _refusal("source.patients_hiv.exists"),
            ("unregistered_reason", "decoy.unregistered_reason"),
        ),
        (
            _refusal("mask.unknown_strategy"),
            ("mask.unknown_strategy", "config.mask.unknown_strategy"),
        ),
        (RuntimeError("cell value"), ("unexpected_error", "decoy.unexpected_error")),
    ],
)
def test_the_code_of_a_run_that_did_not_succeed(error: Exception, expected: tuple) -> None:
    assert run_reason(error) == expected


def test_a_code_of_the_cli_is_sent_and_reads_as_unregistered_in_a_trace() -> None:
    error = NativeGateError(SafeText.const("no"), code="native_required_missing")
    assert run_reason(error) == ("native_required_missing", "decoy.unregistered_reason")
