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
    assert str(message_of(exc)) == exc.message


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


# --- AC1f1: the io classes and the layout descriptors ---------------------------------------


def _layout_fields(descriptor: object, plain: str | None = None) -> dict:
    """One valid operand per slot, chosen from the slot's declared type; `plain` puts a plain
    `str` in every place slot instead (the wrong kind of operand)."""
    import inspect
    from pathlib import Path as _Path

    from decoy._display import Loc

    fields: dict = {}
    for name, param in inspect.signature(descriptor.typed).parameters.items():  # type: ignore[attr-defined]
        note = str(param.annotation)
        if name == "rule":
            fields[name] = "key"
        elif name == "known":
            fields[name] = ("alpha", "beta")
        elif note.startswith("str") or note == "object":
            fields[name] = "alpha"
        elif note == "int":
            fields[name] = 3
        elif plain is not None:
            fields[name] = plain
        elif note.startswith("Label"):
            fields[name] = Loc.of("targets", "t", "path")
        else:
            fields[name] = _Path("a/b")
    return fields


def test_k1_a_plain_str_in_a_layout_place_slot_is_a_sink_miss_never_echoed() -> None:
    from decoy.cli.io import _layout_errors as registry

    marker = f"https://user:{CANARY}@host.example/x"
    for descriptor in [*registry.GATE_DESCRIPTORS, *registry.WARNING_DESCRIPTORS]:
        fields = _layout_fields(descriptor, plain=marker)
        if not any(v == marker for v in fields.values()):
            continue  # a descriptor with no place slot
        with strict_checks(), pytest.raises(SinkMissError):
            descriptor.message(**fields)
        assert CANARY not in descriptor.message(**fields), descriptor.code


def test_k1_every_layout_descriptor_builds_typed_text_with_a_matching_str() -> None:
    from decoy.cli.io import _layout_errors as registry

    descriptors = [*registry.GATE_DESCRIPTORS, *registry.WARNING_DESCRIPTORS]
    assert len(descriptors) >= 29
    for descriptor in descriptors:
        fields = _layout_fields(descriptor)
        with strict_checks():
            error = descriptor.error(**fields)
        typed = message_of(error)
        assert type(typed) is SafeText, descriptor.code
        assert str(error) == error.message == str(typed) == descriptor.message(**fields)
        assert error.code == descriptor.code


def test_k1_a_layout_slot_that_is_not_a_plain_name_or_path_shows_withheld() -> None:
    from decoy.cli.io import PIPELINE_NAME_INVALID, PROJECT_ROOT_REFUSED

    url = f"https://user:{CANARY}@host.example/x"
    assert CANARY not in PIPELINE_NAME_INVALID.error(name=url).message
    assert "not a valid pipeline name" in PIPELINE_NAME_INVALID.error(name=url).message
    assert CANARY not in PROJECT_ROOT_REFUSED.error(path=url).message


def test_k1_target_format_error_keeps_typed_text_and_reads_as_before() -> None:
    from decoy.cli.io import TargetFormatError
    from decoy.cli.io._target_text import unreadable_format

    exc = TargetFormatError("target_format_unreadable", unreadable_format())
    assert message_of(exc) == unreadable_format()
    assert str(exc) == "the file's format cannot be determined"
    assert exc.code == "target_format_unreadable"
    with strict_checks(), pytest.raises(SinkMissError):
        TargetFormatError("target_format_unreadable", CANARY)  # type: ignore[arg-type]
    assert CANARY not in str(TargetFormatError("c", CANARY))  # type: ignore[arg-type]


def test_k1_target_format_issue_text_names_the_table_through_the_display_rule() -> None:
    from decoy.cli.io import target_format_issues

    cfg = {"targets": {f"https://u:{CANARY}@h/x": {"type": "file", "path": "a.csv", "format": "x"}}}
    (issue,) = target_format_issues(cfg, chunked=False)
    assert type(issue.message) is SafeText
    assert CANARY not in str(issue.message)
    assert str(issue.message) == (
        "targets.<withheld>: unsupported target format; expected csv, parquet or fixed_width"
    )


def test_k1_scan_set_format_error_keeps_text_and_prefixes_the_code_once() -> None:
    from decoy.cli.io import ScanSetFormatError, scan_set_from_data

    with strict_checks(), pytest.raises(ScanSetFormatError) as caught:
        scan_set_from_data({"x": CANARY})
    assert str(caught.value) == "scan.saved_scan_schema_unsupported: " + (
        "the file has no scan_schema tag (expected scan-set/v1); "
        "rerun decoy scan --output to save a new one"
    )
    assert type(message_of(caught.value)) is SafeText
    with strict_checks(), pytest.raises(SinkMissError):
        ScanSetFormatError(CANARY)  # type: ignore[arg-type]
    with strict_checks(), pytest.raises(ScanSetFormatError) as odd:
        scan_set_from_data({"scan_schema": f"scan-set/v9 {CANARY}"})
    assert CANARY not in str(odd.value)


def test_k1_scan_set_table_names_go_through_the_display_rule() -> None:
    from decoy.cli.io import ScanSetFormatError, select_table

    scan = {"tables": [{"name": "a"}, {"name": f"s3://u:{CANARY}@h/k"}]}
    with pytest.raises(ScanSetFormatError) as caught:
        select_table(scan, "other")
    assert str(caught.value) == "the scan has no table 'other'; it holds: a, <withheld>"


def test_k1_duckdb_source_error_never_echoes_the_flag_value() -> None:
    from decoy.cli._duckdb_source import DuckDBSourceError, parse_flag

    for value in (
        f"https://user:{CANARY}@host.example/db",
        f"s3://user:{CANARY}@host.example/b=db.duckdb",
        f"x y:{CANARY}=db.duckdb",
        f"{CANARY}=",  # a table the name mint accepts, with an empty path
        f"{CANARY}",  # no `=`
    ):
        with pytest.raises(DuckDBSourceError) as caught:
            parse_flag(value)
        assert CANARY not in str(caught.value)
        assert type(message_of(caught.value)) is SafeText
    with strict_checks(), pytest.raises(SinkMissError):
        DuckDBSourceError(CANARY)  # type: ignore[arg-type]


def _raise(error: Exception) -> None:
    raise error


def test_k1_every_duckdb_refusal_is_a_fixed_text_with_no_flag_operand(tmp_path: Path) -> None:
    from decoy.cli._duckdb_source import DuckDBSourceError, acquire_relation, parse_flag

    missing = tmp_path / f"{CANARY}.duckdb"
    (tmp_path / "t.duckdb").write_bytes(b"")
    cases = [
        lambda: parse_flag(f"{CANARY}="),
        lambda: parse_flag(f"{CANARY}"),
        lambda: parse_flag("a-b.c=x.duckdb"),
        lambda: acquire_relation(missing, "t", tmp_path),
        lambda: acquire_relation(tmp_path / "t.duckdb", f"{CANARY}$", tmp_path),
        lambda: _raise(DuckDBSourceError.table_not_declared()),
    ]
    for run in cases:
        with strict_checks(), pytest.raises(DuckDBSourceError) as caught:
            run()
        assert CANARY not in str(caught.value)
        assert str(tmp_path) not in str(caught.value)


def test_k1_a_layout_refusal_is_a_typed_gate_finding(tmp_path: Path) -> None:
    from decoy.cli.gate._layers import layout_findings

    config = tmp_path / "pipeline.yaml"
    raw = {"targets": {"t": {"type": "file", "format": "csv", "path": "../escape.csv"}}}
    findings = layout_findings(config, raw)
    assert findings
    assert all(type(f.message) is SafeText for f in findings)


def test_k1_a_nested_arrow_type_names_its_children_through_the_name_rule() -> None:
    import pyarrow as pa

    from decoy.cli.io._target_text import csv_unsupported_type

    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.c2lnbmF0dXJl"
    nested = [
        pa.struct([(jwt, pa.int64())]),
        pa.list_(pa.field(jwt, pa.int64())),
        pa.large_list(pa.field(jwt, pa.int64())),
        pa.list_(pa.field("item", pa.struct([(jwt, pa.string())]))),
        pa.list_(pa.field(jwt, pa.int64()), 3),
        pa.struct([("a", pa.dictionary(pa.int8(), pa.struct([(jwt, pa.int64())])))]),
        pa.list_view(pa.field(jwt, pa.int64())),
        pa.large_list_view(pa.field(jwt, pa.int64())),
        pa.run_end_encoded(pa.int32(), pa.struct([(jwt, pa.int64())])),
    ]
    for kind in nested:
        assert jwt not in str(csv_unsupported_type("t", "c", kind)), kind
    view = str(csv_unsupported_type("t", "c", pa.list_view(pa.field("x", pa.int8()))))
    assert "<withheld>" in view and "x" not in view.split("Arrow type")[1].split(",")[0]
    plain = str(csv_unsupported_type("t", "c", pa.struct([("a", pa.int64()), ("b", pa.string())])))
    assert "struct<a: int64, b: string>" in plain
    assert "list<item: int64>" in str(csv_unsupported_type("t", "c", pa.list_(pa.int64())))
    required = pa.struct([pa.field("a", pa.int64(), nullable=False)])
    assert "struct<a: int64 not null>" in str(csv_unsupported_type("t", "c", required))
