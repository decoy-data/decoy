"""The live memory-fit notice (MEMLIMIT-REFUSE M5): one value-free stderr line, nothing else.

The events are WarningEvent-shaped (kind, code, table, reason.context.counts), so these tests
run on an engine that does not send the warning yet.
"""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from decoy.ui.output import OutputMode, OutputState
from decoy.ui.progress import MEMORY_FIT_UNVERIFIED_CODE, memory_fit_notice

TABLE_CANARY = "CANARYtable9e2"


def _state(mode: OutputMode = OutputMode.default) -> tuple[OutputState, StringIO, StringIO]:
    out, err = StringIO(), StringIO()
    state = OutputState(
        mode=mode,
        verbose=False,
        console=Console(file=out, force_terminal=False, width=200),
        err_console=Console(file=err, force_terminal=False, width=200),
    )
    return state, out, err


def _event(code: str = MEMORY_FIT_UNVERIFIED_CODE, counts: object = None) -> SimpleNamespace:
    if counts is None:
        counts = (("budget_bytes", 200), ("host_limit_bytes", 300), ("lower_bound_bytes", 100))
    return SimpleNamespace(
        kind="warning",
        code=code,
        table=TABLE_CANARY,
        reason=SimpleNamespace(context=SimpleNamespace(counts=counts)),
    )


def test_the_notice_is_one_stderr_line_with_the_three_integers_and_no_table_name() -> None:
    state, out, err = _state()
    memory_fit_notice(state)(_event())
    assert err.getvalue() == (
        "Memory fit not proven: lower bound 100 bytes, budget 200 bytes, "
        "host limit 300 bytes. The run continues.\n"
    )
    assert TABLE_CANARY not in err.getvalue()
    assert out.getvalue() == ""


def test_another_code_prints_nothing() -> None:
    """Mutation: print on any warning code and this goes red."""
    state, _out, err = _state()
    memory_fit_notice(state)(_event(code="some_other_warning"))
    assert err.getvalue() == ""


@pytest.mark.parametrize("mode", [OutputMode.quiet, OutputMode.json])
def test_quiet_and_json_runs_print_nothing(mode: OutputMode) -> None:
    state, _out, err = _state(mode)
    memory_fit_notice(state)(_event())
    assert err.getvalue() == ""


def test_a_non_warning_event_with_the_code_prints_nothing() -> None:
    state, _out, err = _state()
    event = _event()
    event.kind = "phase"
    memory_fit_notice(state)(event)
    assert err.getvalue() == ""


@pytest.mark.parametrize(
    "counts",
    [
        (),
        (("budget_bytes", 200), ("host_limit_bytes", 300)),
        (("budget_bytes", 200), ("host_limit_bytes", 300), ("lower_bound_bytes", True)),
        (("budget_bytes", 200), ("host_limit_bytes", 300), ("lower_bound_bytes", "100")),
        None,
    ],
)
def test_a_notice_without_three_whole_counts_prints_nothing(counts: object) -> None:
    state, _out, err = _state()
    event = _event()
    event.reason.context.counts = counts
    memory_fit_notice(state)(event)
    assert err.getvalue() == ""


def test_the_notice_prints_with_the_spinner_off_on_a_non_terminal() -> None:
    state, _out, err = _state()
    assert not state.err_console.is_terminal
    memory_fit_notice(state)(_event())
    assert err.getvalue().count("\n") == 1
