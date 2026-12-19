"""AC1g5 K1: the scan, scaffold and init classes carry the `SafeText` they were raised with."""

from __future__ import annotations

import pytest
from decoy_engine.safe_output import SafeText, strict_checks

from decoy._config_file import PIPELINE_SUFFIXES
from decoy._safe_messages import SinkMissError, message_of
from decoy.cli.io import PIPELINES_DIR
from decoy.cli.project import ScaffoldError, init_text
from decoy.cli.project._columns import UnsafeNameError
from decoy.cli.project._scaffold import ScaffoldRefused
from decoy.cli.scanning import (
    DetectorsUsageError,
    SampleStrategy,
    ScanUsageError,
    _multi,
    _scan_text,
)

CANARY = "DECOY_CANARY_F31_G5Q2"
TEXT = SafeText.const("refused: names a flag only.")


def _build(cls: type[Exception]) -> Exception:
    if cls is ScaffoldError:
        return ScaffoldError(TEXT, internal=True)
    return cls(TEXT)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "cls", [ScanUsageError, ScaffoldRefused, ScaffoldError, DetectorsUsageError]
)
def test_k1_the_class_keeps_its_text_and_reads_as_before(cls: type[Exception]) -> None:
    exc = _build(cls)
    assert message_of(exc) == TEXT
    assert str(exc) == "refused: names a flag only."


@pytest.mark.parametrize(
    "cls", [ScanUsageError, ScaffoldRefused, ScaffoldError, DetectorsUsageError]
)
def test_k1_a_plain_str_is_a_sink_miss_and_is_never_kept(cls: type[Exception]) -> None:
    def build() -> Exception:
        if cls is ScaffoldError:
            return ScaffoldError(CANARY, internal=True)  # type: ignore[arg-type]
        return cls(CANARY)  # type: ignore[call-arg]

    with strict_checks(), pytest.raises(SinkMissError):
        build()
    exc = build()
    assert message_of(exc) is None
    assert CANARY not in str(exc) + repr(exc)


@pytest.mark.plain_sink_text
def test_k1_a_plain_str_hint_is_a_sink_miss() -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        ScanUsageError(TEXT, CANARY)  # type: ignore[arg-type]
    exc = ScanUsageError(TEXT, CANARY)  # type: ignore[arg-type]
    assert CANARY not in str(exc.hint_text)


def test_k1_scan_usage_error_stays_a_value_error_for_the_python_api() -> None:
    assert isinstance(ScanUsageError(TEXT), ValueError)
    assert isinstance(UnsafeNameError(), ValueError)


def test_k1_unsafe_name_error_carries_its_fixed_text() -> None:
    exc = UnsafeNameError()
    assert message_of(exc) == init_text.unsafe_name()
    assert str(exc) == "A source, table or column name holds a control character."


def test_the_output_kind_text_lists_the_loaders_suffixes() -> None:
    assert str(init_text.output_kind()) == (
        f"-o must name a file that ends in {', '.join(PIPELINE_SUFFIXES)}, or be - for stdout."
    )


def test_the_linked_folder_text_names_the_pipelines_folder() -> None:
    assert str(init_text.folder_linked("a")).startswith(f"{PIPELINES_DIR}/a is, or sits under")


def test_the_closed_scan_words_equal_their_sources() -> None:
    assert str(_scan_text.bad_strategy()) == (
        f"strategy must be one of {[s.value for s in SampleStrategy]}."
    )
    assert str(_scan_text.bad_format(False)) == (
        f"--format must be one of {sorted(_multi._FORMAT_FLAG)}."
    )


def test_the_scan_flag_table_covers_every_option_of_init() -> None:
    from decoy.cli.project import ScanOptions

    keys = {f.value for f in init_text.ScanFlag}
    assert len(keys) == len(ScanOptions.__dataclass_fields__)
    for flag in init_text.ScanFlag:
        assert str(flag.text()) == flag.value


def test_the_two_scan_spellings_name_their_own_words() -> None:
    cli = str(_scan_text.names_one_csv(False))
    api = str(_scan_text.names_one_csv(True))
    assert cli == "--column-names applies to exactly one CSV file."
    assert api == "column_names applies to exactly one CSV file."


def test_k1_unsupported_source_error_is_typed_and_a_value_error() -> None:
    from decoy.cli.project import UnsupportedSourceError

    exc = UnsupportedSourceError(init_text.unsupported_extension(".xlsx"))
    assert isinstance(exc, ValueError)
    assert str(exc) == "unsupported file extension .xlsx; expected .csv, .tsv, or .parquet"
    with strict_checks(), pytest.raises(SinkMissError):
        UnsupportedSourceError(CANARY)  # type: ignore[arg-type]
