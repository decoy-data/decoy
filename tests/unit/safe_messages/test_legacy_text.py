"""The legacy text marker and the test switch (F31 AC1h S0).

`legacy_text` is the one way to build old plain text. With `DECOY_TEST_STRICT_PLAIN_TEXT` set (the
autouse fixture in `tests/conftest.py` sets it), a plain `str` at a table B sink is a crash; a
`LegacyText` passes. With the switch unset (`plain_sink_text`), every sink writes the bytes it
wrote before the marker existed.
"""

from __future__ import annotations

import copy
import dataclasses
import pickle
import subprocess
import sys
from types import SimpleNamespace

import click
import pytest
from decoy_engine.safe_output import SafeText
from tests.child_env import child_env

import decoy.ui.output
from decoy import __main__ as entry
from decoy._safe_messages import (
    STRICT_PLAIN_TEXT,
    LegacyText,
    SinkMissError,
    checked_for_sink,
    engine_text_or,
    fallback_text,
    is_legacy,
    legacy_text,
    render,
)
from decoy.cli import ci
from decoy.cli.gate._layers import GateFinding
from decoy.cli.gate._run import _summary
from decoy.cli.preflight._result import _PreflightAccumulator
from decoy.cli.run import _result
from decoy.ui.output import emit_crash_text, emit_error, setup_output


def _state(json_: bool = False):
    return setup_output(json_, False, False)


def _ctx(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(_result, "_write_file", lambda ctx, doc: doc)
    return SimpleNamespace(state=_state(), result=None)


# ---- R17: the marker ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, 3, b"x", ["x"], type("S", (str,), {})("x")])
def test_r17_legacy_text_refuses_anything_but_a_str(bad: object) -> None:
    with pytest.raises(TypeError):
        legacy_text(bad)  # type: ignore[call-overload]


def test_r17_a_marker_cannot_be_built_without_the_mint() -> None:
    with pytest.raises(TypeError):
        LegacyText("x")


def test_r17_the_mint_keeps_a_marker_and_a_typed_text_as_they_are() -> None:
    marked = legacy_text("x")
    typed = SafeText.const("x")
    assert type(marked) is LegacyText and legacy_text(marked) is marked
    assert legacy_text(typed) is typed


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
def test_r17_a_copy_is_an_exact_legacy_text_with_the_same_text(rebuild) -> None:
    first = legacy_text("same words")
    again = rebuild(first)
    assert type(again) is LegacyText and again == "same words"


@dataclasses.dataclass
class _Holder:
    text: object


def test_the_one_exact_type_test_for_old_text() -> None:
    assert is_legacy("x") and is_legacy(legacy_text("x"))
    assert not is_legacy(SafeText.const("x")) and not is_legacy(None)
    assert not is_legacy(type("S", (str,), {})("x"))
    assert type(render(legacy_text("x"))) is str


# ---- R12: a child interpreter is strict too, and reads the switch at call time -------------------

CHILD = f"""
import os
from decoy._safe_messages import SinkMissError, checked_for_sink
try:
    checked_for_sink("probe", site="child.probe")
except SinkMissError as miss:
    print("MISS", miss.site)
else:
    print("RETURNED")
os.environ.pop("{STRICT_PLAIN_TEXT}", None)
back = checked_for_sink("probe", site="child.probe")
print("BACK", back)
"""


def test_r12_a_child_interpreter_inherits_the_switch_and_reads_it_at_call_time() -> None:
    run = subprocess.run(
        [sys.executable, "-c", CHILD], env=child_env(), capture_output=True, text=True, check=True
    )
    assert run.stdout.split("\n")[:2] == ["MISS child.probe", "BACK Operation failed."]


# ---- R1 to R5: with the switch on, a plain str at a sink crashes before any write -----------------


def test_r1_emit_error_refuses_a_plain_message_then_a_plain_hint(capsys) -> None:
    with pytest.raises(SinkMissError):
        emit_error(_state(), "x", "plain")
    with pytest.raises(SinkMissError):
        emit_error(_state(), "x", SafeText.const("ok"), hint="plain")
    out, err = capsys.readouterr()
    assert (out, err) == ("", "")


@pytest.mark.parametrize("json_", [False, True])
@pytest.mark.parametrize("bad", ["message", "hint"])
def test_r1_a_failing_message_or_hint_is_refused_before_anything_is_written(
    json_: bool, bad: str, capsys
) -> None:
    """Both texts pass the one check before either mode writes a byte; the hint never prints
    after a message was already written."""
    ok = SafeText.const("ok")
    args = ("plain", ok) if bad == "message" else (ok, "plain")
    with pytest.raises(SinkMissError) as caught:
        emit_error(_state(json_), "x", args[0], hint=args[1])  # type: ignore[arg-type]
    assert caught.value.site == "ui.emit_error"
    assert capsys.readouterr() == ("", "")


def test_r2_every_report_sink_refuses_a_plain_str(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(monkeypatch)
    marked = SafeText.const("ok")
    calls = [
        lambda: _result.report_error(ctx, {}, "plain"),
        lambda: _result.report_error(ctx, {}, marked, hint="plain"),
        lambda: _result.report_error(
            ctx,
            {},
            marked,
            human_line=_result.HumanLine("plain"),  # type: ignore[arg-type]
        ),
        lambda: _result.finish_error(ctx, SimpleNamespace(exit_code=1), marked, hint="plain"),
        lambda: _PreflightAccumulator().add_fail("n", "plain"),
        lambda: emit_crash_text("plain", hint=fallback_text("h")),  # type: ignore[arg-type]
        lambda: emit_crash_text(fallback_text("m"), hint="plain"),  # type: ignore[arg-type]
        lambda: emit_crash_text(
            fallback_text("m"),
            hint=fallback_text("h"),
            traceback_note="plain",  # type: ignore[arg-type]
        ),
        lambda: ci._refuse("plain"),  # type: ignore[arg-type]
    ]
    for call in calls:
        with pytest.raises(SinkMissError):
            call()


def test_r3_a_fixed_fallback_that_is_plain_is_refused() -> None:
    plain = engine_text_or(lambda: str(ValueError("x")), "fallback")
    with pytest.raises(SinkMissError):
        emit_error(_state(), "x", plain)


def test_r4_a_dict_expansion_is_checked_like_a_keyword() -> None:
    with pytest.raises(SinkMissError):
        emit_error(_state(), "x", **{"message": "x"})  # type: ignore[arg-type]


def test_r5_a_module_attribute_call_is_checked_too() -> None:
    with pytest.raises(SinkMissError):
        decoy.ui.output.emit_error(_state(), "x", "plain")


def test_typed_text_and_a_fixed_fallback_pass_every_sink(capsys) -> None:
    emit_error(_state(), "x", SafeText.const("one"), hint=fallback_text("two"))
    assert capsys.readouterr().err.splitlines() == ["error: one", "  hint: two"]
    assert checked_for_sink(fallback_text("x"), site="t") == "x"


def test_a_legacy_marker_is_not_text_a_sink_accepts() -> None:
    with pytest.raises(SinkMissError):
        checked_for_sink("x", site="t")
    assert str(checked_for_sink(legacy_text("x"), site="t")) == "Operation failed."


# ---- R6: with the switch unset, a plain str is withheld, never written --------------------------


@pytest.mark.plain_sink_text
def test_r6_a_plain_str_is_withheld_at_every_sink(capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    emit_error(_state(), "x", "plain", hint="why")
    assert capsys.readouterr().err.splitlines() == [
        "error: Operation failed.",
        "  hint: Operation failed.",
    ]
    ctx = _ctx(monkeypatch)
    _result.report_error(ctx, {}, "run text", hint="run hint")
    assert capsys.readouterr().err.splitlines() == [
        "error: Operation failed.",
        "  hint: Operation failed.",
    ]
    acc = _PreflightAccumulator()
    acc.add_fail("n", "plain check")
    assert acc.to_dicts()[0]["message"] == "Operation failed."


@pytest.mark.plain_sink_text
@pytest.mark.parametrize("json_", [False, True])
def test_r6_both_the_message_and_the_hint_are_checked_in_every_mode(json_: bool, capsys) -> None:
    emit_error(_state(json_), "x", SafeText.const("ok"), hint="DECOY_CANARY_HINT")
    out, err = capsys.readouterr()
    assert "DECOY_CANARY_HINT" not in out + err
    emit_error(_state(json_), "x", "DECOY_CANARY_MESSAGE", hint=SafeText.const("fix"))
    out, err = capsys.readouterr()
    assert "DECOY_CANARY_MESSAGE" not in out + err


def test_r6_the_note_is_written_only_when_it_is_given(capsys) -> None:
    emit_crash_text(fallback_text("m"), hint=fallback_text("h"))
    assert capsys.readouterr().err == "error: m\n  hint: h\n"


# ---- R8: the gate summary is typed text for every first finding --------------------------------


@pytest.mark.parametrize("switch", [True, False])
def test_r8_the_summary_of_a_typed_finding_is_typed_text(
    switch: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not switch:
        monkeypatch.delenv(STRICT_PLAIN_TEXT)
    first = GateFinding("config", "error", "c", SafeText.const("boom"))
    text = _summary(2, first)
    assert type(text) is SafeText
    assert str(text) == (
        "2 error(s) found before the run; first: boom. Run `decoy validate CONFIG` for the full report."
    )


@pytest.mark.plain_sink_text
@pytest.mark.parametrize("make", [str, legacy_text])
def test_r8_a_plain_or_marked_first_finding_gives_typed_summary_with_the_withheld_label(
    make,
) -> None:
    first = GateFinding("config", "error", "c", make("DECOY_CANARY_BOOM"))  # type: ignore[arg-type]
    text = _summary(1, first)
    assert type(text) is SafeText
    assert "DECOY_CANARY_BOOM" not in str(text) and "first: Operation failed." in str(text)


# ---- R10: the gate hint is checked at construction, so both surfaces read a checked field ------


def test_r10_a_typed_message_with_a_plain_hint_is_refused() -> None:
    with pytest.raises(SinkMissError):
        GateFinding("config", "error", "c", SafeText.const("m"), hint="plain")  # type: ignore[arg-type]


@pytest.mark.plain_sink_text
def test_r10_a_typed_message_with_a_plain_hint_is_withheld_in_production() -> None:
    finding = GateFinding(
        "config",
        "error",
        "c",
        SafeText.const("m"),
        hint="DECOY_CANARY_H",  # type: ignore[arg-type]
    )
    assert finding.hint_text == "Operation failed."


def test_r10_a_typed_message_with_a_typed_hint_keeps_the_hint() -> None:
    finding = GateFinding("config", "error", "c", SafeText.const("m"), hint=SafeText.const("h"))
    assert finding.hint_text == "h"


def test_r10_a_marked_hint_is_withheld() -> None:
    finding = GateFinding(
        "config",
        "error",
        "c",
        SafeText.const("m"),
        hint=legacy_text("DECOY_CANARY_H"),  # type: ignore[arg-type]
    )
    assert finding.hint_text == "Operation failed."


# ---- R11: the engine-down and crash twins ------------------------------------------------------


@pytest.mark.parametrize("json_", [False, True])
def test_r11a_the_usage_refusal_without_the_engine_writes_the_fixed_pair(
    json_: bool, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    def down(exc, command):
        raise ImportError("engine")

    monkeypatch.setattr("decoy.ui.usage_text._typed_usage_text", down)
    code = entry._usage_refusal(click.UsageError("x"), click.Command("c"), "c", json_)
    out, err = capsys.readouterr()
    assert code == 2
    if json_:
        assert '"error": "Invalid command line."' in out
        assert '"hint": "see --help for this command"' in out
    else:
        assert err.splitlines() == [
            "error: [cli.usage] Invalid command line.",
            "  hint: see --help for this command",
        ]


def test_r11b_a_crash_writes_its_two_lines(capsys) -> None:
    entry._report_crash("RuntimeError", command="c", json_=False, verbose=False, debug=False)
    assert capsys.readouterr().err == (
        "error: internal error (RuntimeError)\n  hint: rerun with --verbose for the full traceback.\n"
    )


def test_r11c_a_verbose_crash_writes_the_note_before_the_traceback(capsys) -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        entry._report_crash("RuntimeError", command="c", json_=False, verbose=True, debug=False)
    lines = capsys.readouterr().err.splitlines()
    assert lines[2] == "(--verbose: traceback below; diagnostic output may contain row data)"
    assert any("RuntimeError" in line for line in lines[3:])


# ---- a new plain Problem is a sink miss; the adapters mint what they produce -----------------------


def test_a_plain_problem_is_a_sink_miss_when_built() -> None:
    from decoy.cli.lang._shared import Problem

    with pytest.raises(SinkMissError):
        Problem("code.x", "plain text")  # type: ignore[arg-type]


def test_a_typed_problem_reaches_refuse_with_its_text(capsys) -> None:
    import typer
    from decoy_engine.safe_output import SafeText

    from decoy.cli.lang._shared import Problem, refuse

    problem = Problem("code.x", SafeText.const("marked"), SafeText.const("fix"))  # type: ignore[arg-type]
    with pytest.raises(typer.Exit):
        refuse(_state(), "fmt", [problem])
    assert capsys.readouterr().err.splitlines()[:2] == ["error: [code.x] marked", "  hint: fix"]
