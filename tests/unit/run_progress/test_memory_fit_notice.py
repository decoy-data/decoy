"""The live memory notice: one value-free stderr line, nothing else.

The events carry a real engine `ReasonRecord`: the engine reads the counts, so a stand-in record
is refused. The consumer is the CLI side of the engine's `SafeCount.memory_fit_counts`. The line holds the sizes, and no table, column or way out.
"""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

import pytest
from decoy_engine.reasons import ReasonContext, ReasonRecord, route
from rich.console import Console

from decoy import _env_flags as env_flags
from decoy.ui.output import OutputMode, OutputState
from decoy.ui.progress import memory_fit_notice

TABLE_CANARY = "CANARYtable9e2"
CODE = str(route.MEMORY_MAY_NOT_FIT)
GIB = 2**30
HOST = (
    "Memory: this job may need about 4.6 GB and this computer has 8.0 GB. "
    "The run goes on, but it may be stopped before it ends.\n"
)


def _state(mode: OutputMode = OutputMode.default) -> tuple[OutputState, StringIO, StringIO]:
    out, err = StringIO(), StringIO()
    state = OutputState(
        mode=mode,
        verbose=False,
        console=Console(file=out, force_terminal=False, width=200),
        err_console=Console(file=err, force_terminal=False, width=200),
    )
    return state, out, err


def _record(counts: dict[str, object] | None = None) -> ReasonRecord:
    wanted = counts or {
        "need_bytes": int(4.6 * GIB),
        "limit_bytes": 8 * GIB,
        "limit_is_container": 0,
    }
    return ReasonRecord.for_reason(
        route.MEMORY_MAY_NOT_FIT, context=ReasonContext.build(counts=wanted)
    )


def _event(code: str = CODE, reason: object = None) -> SimpleNamespace:
    return SimpleNamespace(
        kind="warning",
        code=code,
        table=TABLE_CANARY,
        reason=_record() if reason is None else reason,
    )


def test_the_notice_is_one_stderr_line_with_the_two_sizes_and_no_table_name() -> None:
    state, out, err = _state()
    memory_fit_notice(state)(_event())
    assert err.getvalue() == HOST
    assert TABLE_CANARY not in err.getvalue()
    assert out.getvalue() == ""


def test_a_container_limit_is_named_as_the_container() -> None:
    state, _out, err = _state()
    counts = {"need_bytes": 3 * GIB, "limit_bytes": 2 * GIB, "limit_is_container": 1}
    memory_fit_notice(state)(_event(reason=_record(counts)))
    assert err.getvalue() == (
        "Memory: this job may need about 3.0 GB and this container allows 2.0 GB. "
        "The run goes on, but it may be stopped before it ends.\n"
    )


def test_another_code_prints_nothing() -> None:
    """Mutation: print on any warning code and this goes red."""
    state, _out, err = _state()
    memory_fit_notice(state)(_event(code="some_other_warning"))
    assert err.getvalue() == ""


def test_quiet_runs_print_nothing() -> None:
    state, _out, err = _state(OutputMode.quiet)
    memory_fit_notice(state)(_event())
    assert err.getvalue() == ""


def test_json_runs_print_the_line_on_stderr_and_nothing_on_stdout() -> None:
    """Mutation: restore the JSON early return and this goes red."""
    state, out, err = _state(OutputMode.json)
    memory_fit_notice(state)(_event())
    assert err.getvalue().count("\n") == 1
    assert err.getvalue() == HOST
    assert out.getvalue() == ""


def test_an_all_child_told_quiet_by_its_parent_prints_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`--quiet` cannot ride with the child's `--json`, so the parent says it by environment."""
    monkeypatch.setenv(env_flags.RUN_ALL_QUIET, "1")
    state, _out, err = _state(OutputMode.json)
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
        {"limit_bytes": 200, "limit_is_container": 0},
    ],
)
def test_a_notice_without_all_its_counts_prints_nothing(counts: dict[str, object]) -> None:
    state, _out, err = _state()
    memory_fit_notice(state)(_event(reason=_record(counts)))
    assert err.getvalue() == ""


@pytest.mark.parametrize("reason", [None, "not a record", SimpleNamespace(context=None)])
def test_a_stand_in_record_prints_nothing(reason: object) -> None:
    """The engine reads only its own record type; a look-alike is refused."""
    state, _out, err = _state()
    event = _event()
    event.reason = reason
    memory_fit_notice(state)(event)
    assert err.getvalue() == ""


def test_the_notice_prints_with_the_spinner_off_on_a_non_terminal() -> None:
    state, _out, err = _state()
    assert not state.err_console.is_terminal
    memory_fit_notice(state)(_event())
    assert err.getvalue().count("\n") == 1
