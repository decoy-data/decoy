"""The fixed engine-free text mark, `fallback_text` (F31 AC1h S1).

`FallbackText` is built only by `fallback_text` from a literal. It passes every sink check, needs
no engine, and is how an error still says something when the engine cannot load. The switch
`DECOY_TEST_STRICT_PLAIN_TEXT` is on for every test here (the autouse fixture in `tests/conftest.py`)
unless a test is marked `plain_sink_text`.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import pickle
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from decoy_engine.safe_output import SafeText
from tests.child_env import child_env

from decoy import _mask_secret, _resources
from decoy._safe_messages import (
    FallbackText,
    LegacyText,
    SafeMessageError,
    SinkMissError,
    checked_fallback,
    checked_or_legacy_str,
    fallback_of,
    fallback_text,
    legacy_text,
    store_builder,
)
from decoy.cli.run import _context, _errors
from decoy.ui.output import emit_error, setup_output
from decoy.ui.usage_text import _FIXED_HINT, _FIXED_MESSAGE, TypedBadParameter


def _state(json_: bool = False):
    return setup_output(json_, False, False)


def _builder() -> SafeText:
    return SafeText.const("typed")


# ---- F1: the mint ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad", [None, 3, b"x", ["x"], SafeText.const("x"), type("S", (str,), {})("x")]
)
def test_f1_fallback_text_refuses_anything_but_a_str(bad: object) -> None:
    with pytest.raises(TypeError):
        fallback_text(bad)  # type: ignore[arg-type]


def test_f1_a_marker_cannot_be_built_without_the_mint() -> None:
    with pytest.raises(TypeError):
        FallbackText("x")


@dataclasses.dataclass
class _Holder:
    text: object


@pytest.mark.parametrize(
    "rebuild",
    [
        copy.copy,
        copy.deepcopy,
        lambda v: pickle.loads(pickle.dumps(v)),  # our own value, round-tripped in memory
        lambda v: dataclasses.asdict(_Holder(v))["text"],
    ],
    ids=["copy", "deepcopy", "pickle", "asdict"],
)
def test_f1_a_copy_is_an_exact_fallback_text_with_the_same_text(rebuild) -> None:
    again = rebuild(fallback_text("same words"))
    assert type(again) is FallbackText and again == "same words"


def test_f1_the_mint_keeps_a_fallback_as_it_is_and_legacy_text_converts_it() -> None:
    fixed = fallback_text("x")
    assert type(fixed) is FallbackText and fallback_text(fixed) is fixed
    converted = legacy_text(fixed)
    assert type(converted) is LegacyText and converted == "x"


# ---- F2: the bridge ----------------------------------------------------------------------------


@pytest.mark.parametrize("switch", [True, False])
def test_f2_the_bridge_returns_the_same_object(
    switch: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not switch:
        monkeypatch.delenv("DECOY_TEST_STRICT_PLAIN_TEXT")
    fixed = fallback_text("x")
    assert checked_or_legacy_str(fixed, site="t") is fixed


@pytest.mark.parametrize("json_", [False, True])
def test_f2_emit_error_writes_a_fallback_in_both_modes(json_: bool, capsys) -> None:
    emit_error(_state(json_), "x", fallback_text("one"), hint=fallback_text("two"))
    out, err = capsys.readouterr()
    if json_:
        document = json.loads(out)
        assert (document["error"], document["hint"]) == ("one", "two")
    else:
        assert err.splitlines() == ["error: one", "  hint: two"]


# ---- F3: the fallback check on every constructor arm -------------------------------------------


def _arms():
    return {
        "store_builder": lambda fb: store_builder(Exception(), _builder, fb),
        "safe_builder": lambda fb: SafeMessageError(_builder, fallback=fb),
        "safe_text": lambda fb: SafeMessageError(SafeText.const("x"), fallback=fb),
        "typed_builder": lambda fb: TypedBadParameter(_builder, fallback=fb),
        "typed_text": lambda fb: TypedBadParameter(SafeText.const("x"), fallback=fb),
    }


@pytest.mark.parametrize("arm", list(_arms()))
def test_f3_a_plain_fallback_is_a_sink_miss_under_the_switch(arm: str) -> None:
    with pytest.raises(SinkMissError):
        _arms()[arm]("plain")


@pytest.mark.parametrize("arm", list(_arms()))
def test_f3_any_other_type_is_a_type_error(arm: str) -> None:
    with pytest.raises(TypeError):
        _arms()[arm](3)


@pytest.mark.parametrize("arm", list(_arms()))
@pytest.mark.parametrize("make", [lambda: fallback_text("ok"), lambda: legacy_text("ok")])
def test_f3_a_marked_fallback_passes_every_arm(arm: str, make) -> None:
    _arms()[arm](make())


@pytest.mark.plain_sink_text
@pytest.mark.parametrize("arm", list(_arms()))
def test_f3_a_plain_fallback_keeps_main_bytes_with_the_switch_off(arm: str) -> None:
    _arms()[arm]("plain")
    exc = SafeMessageError(lambda: None, fallback="plain")
    assert str(exc) == "plain"
    assert TypedBadParameter(lambda: None, fallback="plain").message == "plain"


def test_f3_the_exact_str_arm_comes_before_is_legacy() -> None:
    assert checked_fallback(fallback_text("x"), site="t") == "x"
    with pytest.raises(SinkMissError):
        checked_fallback("x", site="t")


# ---- F5, F6: the moved constants ---------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        _FIXED_MESSAGE,
        _FIXED_HINT,
        _resources._ENGINE_FREE_TEXT,
        _context._PARAMETER_FALLBACK,
        _errors._VERBOSE_HINT,
        _mask_secret.BOTH_SET,
        _mask_secret.INVALID,
        _mask_secret.UNKNOWN_PROVIDER,
    ],
)
def test_f5_every_moved_constant_is_an_exact_fallback_text(value: object) -> None:
    assert type(value) is FallbackText


def test_f5_the_entry_point_and_default_constants_are_fallback_text() -> None:
    from decoy import __main__ as entry

    assert type(entry._VERBOSE_HINT) is FallbackText and type(entry._VERBOSE_NOTE) is FallbackText
    assert type(SafeMessageError(_builder).__dict__["_safe_fallback"]) is FallbackText


def test_f5_the_mask_secret_problem_is_a_fallback_text() -> None:
    assert type(_mask_secret.mask_secret_ref_problem("bogus")) is FallbackText


def test_f6_an_equal_plain_string_stores_the_canonical_fallback_text() -> None:
    plain = str(_mask_secret.BOTH_SET)
    assert type(plain) is str
    exc = _mask_secret.MaskSecretFlagError(plain)
    stored = fallback_of(exc)
    assert stored is _mask_secret.BOTH_SET and type(stored) is FallbackText


def test_f6_an_unknown_text_is_still_a_key_error() -> None:
    with pytest.raises(KeyError):
        _mask_secret.MaskSecretFlagError("not one of the three")


# ---- F4: no engine ------------------------------------------------------------------------------

NO_ENGINE = """
import sys
sys.modules["decoy_engine"] = None  # an import of the engine now raises ImportError
from decoy._safe_messages import fallback_text, fallback_of
from decoy import _resources, _mask_secret
from decoy.ui.usage_text import TypedBadParameter, usage_text
from decoy.cli.run._context import ParameterRefusal

assert str(fallback_text("x")) == "x"
res = _resources.ResourceError("--threads", "count")
print("RES", res.shown == _resources._ENGINE_FREE_TEXT, str(res) == res.shown)
flag = _mask_secret.MaskSecretFlagError(_mask_secret.BOTH_SET)
print("FLAG", flag.shown == _mask_secret.BOTH_SET, str(flag) == _mask_secret.BOTH_SET)
typed = TypedBadParameter(lambda: 1 / 0)
print("TYPED", typed.message)
refusal = ParameterRefusal(lambda: 1 / 0, param="master_key")
print("REFUSAL", refusal.message)
print("USAGE", usage_text(typed, None))
from decoy.__main__ import _report_crash
try:
    raise RuntimeError("boom")
except RuntimeError:
    _report_crash("Boom", command="c", json_=False, verbose=True, debug=False)
print("IMPORTED", any(m.startswith("decoy_engine") and sys.modules[m] is not None for m in sys.modules))
"""


def test_f4_every_reader_of_a_stored_fallback_works_with_the_engine_blocked(tmp_path: Path) -> None:
    run = subprocess.run(
        [sys.executable, "-c", NO_ENGINE],
        env=child_env(),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    lines = run.stdout.splitlines()
    assert lines[:3] == ["RES True True", "FLAG True True", "TYPED Invalid command line."]
    assert lines[3] == "REFUSAL invalid command-line parameter."
    assert "Invalid command line." in lines[4] and "see --help for this command" in lines[4]
    assert lines[-1] == "IMPORTED False"
    assert "error: internal error (Boom)" in run.stderr
    assert "hint: rerun with --verbose for the full traceback." in run.stderr
    assert "(--verbose: traceback below; diagnostic output may contain row data)" in run.stderr


def test_f4_a_typed_bad_parameter_is_a_click_error() -> None:
    assert isinstance(TypedBadParameter(_builder), typer.BadParameter)
