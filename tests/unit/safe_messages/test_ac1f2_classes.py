"""AC1f2: `config_refusal`, the mask-secret texts, `FitSourceError` and `ResourceError` carry
typed text, and nothing outside the fixed text and the typed slots reaches it."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from decoy_engine.safe_output import SafeText, strict_checks

from decoy import _mask_secret
from decoy import _mask_secret_guidance as guidance
from decoy._config_file import (
    ConfigFileError,
    ConfigProblem,
    config_refusal,
    load_config_mapping,
)
from decoy._resources import ResourceError
from decoy._safe_messages import SinkMissError, message_of
from decoy._source_positions import Position
from decoy.cli.extras import secret_refusal_text
from decoy.cli.gen import declared_column
from decoy.cli.gen._fit import FitSourceError, _missing_columns_text, fit_exact_snapshot

CANARY = "DECOY_CANARY_F31_2R8P"
SIZE = 'must be a size such as 8GiB, 512MiB or 4000000000, or "auto"'
COUNT = 'must be a whole number from 1 to 65535, or "auto"'
FIXED_SECRET = "the mask secret could not be admitted. See `decoy explain keys`."


class _Coded(Exception):
    def __init__(self, code: str | None) -> None:
        super().__init__(CANARY)
        self.code = code


def _plain(text: object) -> str:
    assert type(text) is SafeText
    return str(text)


# --- config_refusal ---------------------------------------------------------------------------


def _load_failure(tmp_path: Path, data: bytes) -> ConfigFileError:
    path = tmp_path / "pipeline.yaml"
    path.write_bytes(data)
    with pytest.raises(ConfigFileError) as info:
        load_config_mapping(path)
    return info.value


@pytest.mark.parametrize(
    ("data", "text"),
    [
        (b"\xff\xfe", "Pipeline YAML is not UTF-8 text."),
        (b"", "Pipeline YAML is empty."),
        (b"- a\n- b\n", "Pipeline YAML must be a YAML mapping (object), not list."),
        (f"k: [{CANARY}\n".encode(), "could not parse YAML: invalid syntax at line 2, column 1"),
        (f"k: !!int {CANARY}\n".encode(), "could not parse YAML: the file is not valid YAML"),
    ],
)
def test_a_yaml_load_failure_gives_typed_text_and_exactly_two_keys(
    tmp_path: Path, data: bytes, text: str
) -> None:
    refusal = config_refusal(_load_failure(tmp_path, data))
    assert list(refusal) == ["message", "code"]
    assert _plain(refusal["message"]) == text


def test_a_token_refusal_leads_with_its_line_and_stays_typed(tmp_path: Path) -> None:
    refusal = config_refusal(_load_failure(tmp_path, b"version: 2\nkey: ${HOME}\n"))
    assert _plain(refusal["message"]).startswith("line 2, column ")
    assert "`${...}` variable token" in str(refusal["message"])
    assert refusal["code"] == "config.variable_token"


def test_the_count_of_the_other_problems_is_typed_too() -> None:
    first = ConfigProblem(
        "yaml.empty",
        "Pipeline YAML is empty.",
        Position(3, None),
        safe=lambda: SafeText.const("one."),
    )
    other = ConfigProblem("yaml.empty", "two.", None)
    refusal = config_refusal(ConfigFileError.from_problems((first, other, other)))
    assert _plain(refusal["message"]) == "line 3: one. (2 more; `decoy validate FILE` lists them)"


def test_an_os_error_gives_typed_text_with_no_path_and_no_code() -> None:
    refusal = config_refusal(FileNotFoundError(2, CANARY, f"/tmp/{CANARY}.yaml"))
    assert refusal["code"] is None
    assert _plain(refusal["message"]) == "could not read the config file: FileNotFoundError."


# --- the mask-secret texts --------------------------------------------------------------------


@pytest.mark.parametrize("surface", ["RUN", "UNMASK", "TOKENIZE", "REPORT_VAULT"])
def test_a_keyed_remedy_is_typed_and_equals_its_constant(surface: str) -> None:
    remedy = getattr(guidance, surface)
    assert _plain(guidance.secret_error_text(_Coded(guidance.CODE), remedy)) == remedy


@pytest.mark.parametrize("code", sorted(guidance.SECRET_REMEDIES))
def test_a_registered_secret_code_is_typed_and_equals_its_remedy(code: str) -> None:
    text = guidance.secret_error_text(_Coded(code), guidance.RUN)
    assert _plain(text) == guidance.SECRET_REMEDIES[code]


@pytest.mark.parametrize(
    ("code", "shown"),
    [
        ("zz_unregistered_code", "zz_unregistered_code"),
        (f"not a code {CANARY}", "mask_secret_error"),
        ("", "mask_secret_error"),
        (None, "mask_secret_error"),
    ],
)
def test_an_unknown_secret_code_gets_the_fixed_message_led_by_a_code_shape(
    code: str | None, shown: str
) -> None:
    text = _plain(guidance.secret_error_text(_Coded(code), guidance.RUN))
    assert text == f"{shown}: {FIXED_SECRET}"
    assert CANARY not in text


def test_an_unknown_keyed_remedy_gets_the_fixed_message() -> None:
    text = guidance.secret_error_text(_Coded(guidance.CODE), CANARY)
    assert _plain(text) == f"{guidance.CODE}: {FIXED_SECRET}"


def _weak() -> _Coded:
    from decoy_engine.reasons.runtime import WEAK_MASK_SECRET

    return _Coded(str.__str__(WEAK_MASK_SECRET))


def _settings(ref: str) -> dict:
    return {"global_settings": {"mask_secret_ref": ref}}


def test_a_short_secret_named_by_env_shows_the_name_after_env() -> None:
    text = secret_refusal_text(_weak(), guidance.RUN, _settings("env:MY_SECRET"))
    assert (
        _plain(text) == guidance.SECRET_REMEDIES["weak_mask_secret"] + " Reference: env:MY_SECRET."
    )


def test_a_short_secret_in_a_file_shows_no_reference() -> None:
    for ref in (f"file:/tmp/{CANARY}.key", "file:/dev/fd/3", "vault://x"):
        text = secret_refusal_text(_weak(), guidance.RUN, _settings(ref))
        assert _plain(text) == guidance.SECRET_REMEDIES["weak_mask_secret"]


def test_only_the_weak_secret_code_names_a_reference() -> None:
    other = _Coded("missing_mask_secret")
    text = secret_refusal_text(other, guidance.RUN, _settings("env:MY_SECRET"))
    assert _plain(text) == guidance.SECRET_REMEDIES["missing_mask_secret"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (_mask_secret.BOTH_SET, _mask_secret.BOTH_SET),
        (_mask_secret.INVALID, _mask_secret.INVALID),
        (_mask_secret.UNKNOWN_PROVIDER, _mask_secret.UNKNOWN_PROVIDER),
    ],
)
def test_the_flag_error_keeps_one_of_three_typed_texts(text: str, expected: str) -> None:
    exc = _mask_secret.MaskSecretFlagError(text)
    assert _plain(message_of(exc)) == expected
    assert str(exc) == expected
    assert CANARY not in repr(exc)


# --- ResourceError ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("where", "code", "text"),
    [
        ("--max-memory", "size", f"--max-memory {SIZE}"),
        ("--threads", "count", f"--threads {COUNT}"),
        ("DECOY_THREADS", "count", f"DECOY_THREADS {COUNT}"),
        ("settings.json resources.threads", "size", f"settings.json resources.threads {SIZE}"),
        (
            "settings.json fit.max_rows",
            "rows",
            "settings.json fit.max_rows must be a whole number of 1 or more",
        ),
        (
            "settings.json",
            "busy",
            "settings.json is being updated by another decoy process; re-run in a moment",
        ),
        ("threads", "detect", "threads could not detect this host's value; set it explicitly"),
    ],
)
def test_a_resource_error_is_typed_with_a_fixed_place_and_reason(
    where: str, code: str, text: str
) -> None:
    exc = ResourceError(where, code)
    assert _plain(message_of(exc)) == text
    assert (str(exc), exc.code) == (text, code)
    assert (exc.__cause__, exc.__context__) == (None, None)


def test_a_resource_error_withholds_a_place_it_does_not_know() -> None:
    exc = ResourceError(f"{CANARY} with spaces", "size")
    assert _plain(message_of(exc)) == f"<withheld> {SIZE}"
    assert CANARY not in str(exc)


# --- FitSourceError ---------------------------------------------------------------------------


def test_a_fit_source_error_keeps_typed_text_and_other_values_are_a_sink_miss() -> None:
    text = SafeText.const("the CSV changed while it was being read; run the command again.")
    exc = FitSourceError(text, "fit_source_changed")
    assert exc.message is text and message_of(exc) is text
    assert (str(exc), exc.code) == (str(text), "fit_source_changed")
    with strict_checks(), pytest.raises(SinkMissError):
        FitSourceError(CANARY.encode())  # type: ignore[arg-type]
    quiet = FitSourceError(CANARY.encode())  # type: ignore[arg-type]
    assert CANARY not in str(quiet) + repr(quiet) + str(quiet.message)


def test_a_fit_source_error_takes_no_plain_string() -> None:
    """The string arm is gone: plain text is a sink miss, so it never reaches a sink."""
    with strict_checks(), pytest.raises(SinkMissError):
        FitSourceError(f"could not read {CANARY} as a CSV.")  # type: ignore[arg-type]
    quiet = FitSourceError(f"could not read {CANARY} as a CSV.")  # type: ignore[arg-type]
    assert CANARY not in str(quiet) + repr(quiet) + str(quiet.message)


def _csv(tmp_path: Path) -> Path:
    path = tmp_path / "in.csv"
    path.write_text("id,ok_name\n1,2\n3,4\n", encoding="utf-8")
    return path


# `_csv`'s two columns, and the two of the unreadable files below.
_CSV_DECLARED = (
    declared_column("--integer", 1, "id"),
    declared_column("--integer", 2, "ok_name"),
)
_BAD_DECLARED = (declared_column("--text", 1, "a"), declared_column("--text", 2, "b"))


def test_missing_columns_are_not_echoed() -> None:
    text = _missing_columns_text("--parse-dates")
    assert _plain(text) == "--parse-dates column(s) not in the CSV."


def test_a_fanout_column_and_the_bins_bound_are_typed(tmp_path: Path) -> None:
    with pytest.raises(FitSourceError) as bins:
        fit_exact_snapshot(_csv(tmp_path), row_limit=100, numeric_bins=1, declared=_CSV_DECLARED)
    assert _plain(bins.value.message) == "--numeric-bins must be a whole number from 2 to 1000."
    assert bins.value.code == "fit_numeric_bins_invalid"
    with pytest.raises(FitSourceError) as fan:
        fit_exact_snapshot(
            _csv(tmp_path), row_limit=100, fanout_columns=["nope"], declared=_CSV_DECLARED
        )
    assert _plain(fan.value.message) == "--fanout column(s) not in the CSV."


@pytest.mark.parametrize("strict", [False, True])
def test_an_unreadable_csv_names_an_ordinary_file_as_typed_and_never_a_cell(
    tmp_path: Path, strict: bool
) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(f"a,b\n1,2,{CANARY}\n", encoding="utf-8")
    with strict_checks() if strict else contextlib.nullcontext():
        with pytest.raises(FitSourceError) as info:
            fit_exact_snapshot(path, row_limit=100, declared=_BAD_DECLARED)
    assert type(info.value.message) is SafeText
    assert str(info.value.message) == f"could not read {path} as a CSV."
    assert str(info.value) == str(info.value.message)
    assert CANARY not in str(info.value)


@pytest.mark.parametrize("strict", [False, True])
def test_an_unreadable_csv_with_a_refused_path_gets_the_fixed_line(
    tmp_path: Path, strict: bool
) -> None:
    """The path rule refuses a bracket (engine 0.28.16). The line then names no path, in
    production and under strict checks alike. Mutation: build the template from the raw slot."""
    path = tmp_path / "bad[vault].csv"
    path.write_text(f"a,b\n1,2,{CANARY}\n", encoding="utf-8")
    with strict_checks() if strict else contextlib.nullcontext():
        with pytest.raises(FitSourceError) as info:
            fit_exact_snapshot(path, row_limit=100, declared=_BAD_DECLARED)
    assert type(info.value.message) is SafeText
    assert str(info.value.message) == "could not read the source file as a CSV."
    assert CANARY not in str(info.value)


def test_the_flag_error_has_no_default_text() -> None:
    with pytest.raises(KeyError):
        _mask_secret.MaskSecretFlagError(CANARY)


def test_a_refusal_is_still_shown_as_plain_text_when_the_engine_cannot_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_engine(*_a: object) -> None:
        raise ImportError("simulated")

    failure = _load_failure(tmp_path, b"")
    monkeypatch.setattr("decoy._config_file._typed_refusal", _no_engine)
    monkeypatch.setattr("decoy._config_file._os_error_text", _no_engine)
    assert config_refusal(failure)["message"] == "the config file could not be used."
    assert config_refusal(FileNotFoundError(CANARY))["message"] == (
        "could not read the config file: FileNotFoundError."
    )
