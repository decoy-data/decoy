"""AC1e K1 to K3: the CLI's run refusals carry the `SafeText` they were raised with."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from decoy_engine.safe_output import SafeText, strict_checks
from tests.e2e.test_run_error_arms import _config
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import SinkMissError, message_of
from decoy.cli.gate import PreRunCheckError
from decoy.cli.gate._layers import GateFinding
from decoy.cli.io import OUTPUT_DIR_UNUSABLE, TargetTableMissingError
from decoy.cli.run._context import (
    DeliveryRefusal,
    EvidenceWriteRefusal,
    IntegrityWriteRefusal,
    RunRefusal,
    UsageRefusal,
)
from decoy.cli.run._errors import OutDirUsageError
from decoy.cli.run._vault import _VaultWriteError

CANARY = "DECOY_CANARY_F31_9K2M"
TEXT = SafeText.const("refused: names a flag only.")
runner = CliRunner()
TEXT_CLASSES = [UsageRefusal, EvidenceWriteRefusal, IntegrityWriteRefusal, DeliveryRefusal]


@pytest.mark.parametrize("cls", TEXT_CLASSES)
def test_k1_a_refusal_keeps_its_text_and_reads_as_before(cls: type[RunRefusal]) -> None:
    exc = cls(TEXT, code="some_code")
    assert message_of(exc) == TEXT
    assert exc.text == TEXT
    assert str(exc) == "refused: names a flag only."
    assert exc.args == ("refused: names a flag only.",)
    assert exc.code == "some_code"


@pytest.mark.parametrize("cls", [*TEXT_CLASSES, _VaultWriteError])
def test_k1_a_plain_str_under_strict_raises_and_in_production_stores_nothing(
    cls: type[Exception],
) -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        cls(CANARY)
    exc = cls(CANARY)
    assert message_of(exc) is None
    assert exc.args == ()
    assert CANARY not in str(exc) + repr(exc)
    if isinstance(exc, RunRefusal):
        assert CANARY not in str(exc.text)


def test_k1_vault_write_error_keeps_the_constant_text() -> None:
    from decoy.cli.run._vault import vault_write_failed_text

    with strict_checks():
        exc = _VaultWriteError(vault_write_failed_text())
    assert str(exc) == str(vault_write_failed_text())
    assert str(exc).startswith("vault_write_failed: the vault could not be written durably")


def test_k1_out_dir_error_keeps_the_code_and_the_message_contract() -> None:
    exc = OutDirUsageError(CANARY)
    assert str(exc) == exc.message == OUTPUT_DIR_UNUSABLE.message()
    assert exc.args == (OUTPUT_DIR_UNUSABLE.message(),)
    assert exc.code == OUTPUT_DIR_UNUSABLE.code
    assert str(message_of(exc)) == f"{exc.code}: {exc.message}"


def test_k1_target_table_missing_names_each_table_as_a_name() -> None:
    with strict_checks():
        exc = TargetTableMissingError(["customers", "orders"])
    assert exc.tables == ("customers", "orders")
    assert (
        str(exc)
        == exc.message
        == ("the engine did not return a declared target table: customers, orders")
    )
    assert str(message_of(exc)) == exc.message


def test_k2_message_of_reads_only_the_stored_typed_field() -> None:
    plain = RuntimeError(CANARY)
    assert message_of(plain) is None
    planted = UsageRefusal(TEXT)
    planted.__dict__["_safe_message"] = CANARY  # a str planted in the field
    planted.args = (CANARY,)
    assert message_of(planted) is None
    assert CANARY not in str(planted.text)


def _run(tmp_path: Path, exc: BaseException, *flags: str):
    cfg = _config(tmp_path)
    with strict_checks(), mock.patch("decoy_engine.run_pipeline", side_effect=exc):
        return runner.invoke(app, ["run", str(cfg), *flags])


def _error(result) -> str:
    return json.loads(result.stdout.strip().splitlines()[0])["error"]


@pytest.mark.parametrize(
    ("exc", "shown"),
    [
        (
            _VaultWriteError(SafeText.const("vault_write_failed: fixed.")),
            "vault_write_failed: fixed.",
        ),
        (UsageRefusal(SafeText.const("--rows names a flag.")), "--rows names a flag."),
        (EvidenceWriteRefusal(SafeText.const("evidence write failed.")), "evidence write failed."),
        (DeliveryRefusal(SafeText.const("nothing was delivered.")), "nothing was delivered."),
        (OutDirUsageError(), f"{OUTPUT_DIR_UNUSABLE.code}: {OUTPUT_DIR_UNUSABLE.message()}"),
        (
            TargetTableMissingError(["customers"]),
            "the engine did not return a declared target table: customers",
        ),
    ],
)
def test_k3_each_class_shows_its_typed_text_in_both_modes(
    tmp_path: Path, exc: Exception, shown: str
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    human = _run(tmp_path / "a", exc)
    assert human.exit_code != 0
    assert shown in " ".join(human.stderr.split())
    as_json = _run(tmp_path / "b", exc, "--json")
    assert as_json.exit_code == human.exit_code
    assert _error(as_json) == shown


def test_k3_a_gate_refusal_with_a_str_finding_reads_as_before(tmp_path: Path) -> None:
    exc = PreRunCheckError.from_findings([GateFinding("config", "error", "some_code", "bad field")])
    result = _run(tmp_path, exc, "--json")
    assert _error(result) == (
        "1 error(s) found before the run; first: bad field. "
        "Run `decoy validate CONFIG` for the full report."
    )


@pytest.mark.parametrize(
    ("flags", "shown"),
    [
        (["--rows", "5000"], "--rows must be a whole number from 1 to 1000."),
        (
            ["--rows", "5", "--chunked", "--vault", "v.bin"],
            "--rows previews generate tables and writes nothing, so it cannot be combined with "
            "--chunked, --vault.",
        ),
        (["--sample-root", "x"], "--sample-root needs --sample."),
        (["--notify", "bogus"], "--notify expects 'kind:target' (kind in webhook, slack, email)."),
        (["--notify", "carrier:x"], "--notify kind must be one of webhook, slack, email."),
        (["--notify", "slack:"], "--notify slack: target is empty."),
    ],
)
def test_k4_usage_refusals_are_typed_with_the_same_words(
    tmp_path: Path, flags: list[str], shown: str
) -> None:
    cfg = _config(tmp_path)
    with strict_checks():
        result = runner.invoke(app, ["run", str(cfg), "--json", *flags])
    assert result.exit_code == 1, result.output
    assert _error(result) == shown


def test_k5_a_malformed_project_marker_keeps_its_path_and_remedy_for_sample(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    marker = tmp_path / "decoy.yaml"
    marker.write_text("kind: something-else\n", encoding="utf-8")
    with strict_checks():
        result = runner.invoke(app, ["run", str(cfg), "--sample", "5", "--json"])
    assert result.exit_code == 1, result.output
    assert _error(result) == (
        f"{marker} is not a valid Decoy project marker: it must be a small YAML file with "
        "`kind: decoy-project/v1`, owned by you and not a link."
    )
