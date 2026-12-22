"""Progress patterns -- spinner, bar, multistage, and the event-fed `decoy run` line. See
CLI_UX_GUIDE.md section 7.

All progress streams to stderr. Auto-disabled when --quiet or stderr is not
a TTY. Commands receive an `OutputState` and pass `state.err_console` (or
`state` itself) into these helpers.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from typing import Iterator

from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)

from decoy._env_flags import run_all_quiet
from decoy._safe_messages import checked, render
from decoy._safe_slots import memory_fit_slots
from decoy.ui.output import OutputMode, OutputState


def _disabled(state: OutputState) -> bool:
    """Progress is suppressed in quiet mode or when stderr is not a TTY."""
    return state.mode is OutputMode.quiet or not state.err_console.is_terminal


@contextmanager
def spinner(state: OutputState, message: str, *, style: str = "dots") -> Iterator[None]:
    """Indeterminate spinner. Use for ops < ~10s with no progress signal.

    `style` is any Rich spinner name -- run `python -m rich.spinner` to see
    the gallery. Default `dots` matches Rich's own default. Notable picks:
    `simpleDotsScrolling` for an ASCII-safe rain-drop feel that complements
    the cloud theme; `line` for a minimal ASCII rotor; `dots12` for a
    Braille trickle.
    """
    if _disabled(state):
        yield
        return
    progress = Progress(
        SpinnerColumn(spinner_name=style),
        TextColumn("[info]{task.description}[/info]"),
        TimeElapsedColumn(),
        console=state.err_console,
        transient=True,
    )
    with progress:
        progress.add_task(message, total=None)
        yield


class _BarHandle:
    def __init__(self, progress: Progress | None, task_id: int | None) -> None:
        self._progress = progress
        self._task_id = task_id

    def advance(self, n: int = 1) -> None:
        if self._progress is not None and self._task_id is not None:
            self._progress.advance(self._task_id, n)


@contextmanager
def progress_bar(
    state: OutputState,
    *,
    total: int,
    label: str,
) -> Iterator[_BarHandle]:
    """Known-length bar with percent / ETA / throughput."""
    if _disabled(state) or total <= 0:
        yield _BarHandle(None, None)
        return
    progress = Progress(
        TextColumn("[info]{task.description}[/info]"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=state.err_console,
        transient=True,
    )
    with progress:
        task_id = progress.add_task(label, total=total)
        yield _BarHandle(progress, task_id)


class _MultistageHandle:
    """Advances through a fixed sequence of named stages.

    Stage labels render as `[<icon>] <label>` lines: `[ ]` pending, `[*]` running,
    `[v]` done. ASCII fallbacks per CLI_UX_GUIDE.md section 14 -- no Unicode
    arrows, em-dashes, or box-drawing.
    """

    PENDING = " "
    RUNNING = "*"
    DONE = "v"

    def __init__(
        self,
        progress: Progress | None,
        task_ids: list[int] | None,
        labels: list[str],
    ) -> None:
        self._progress = progress
        self._task_ids = task_ids
        self._labels = labels
        self._idx = 0

    def _render(self, idx: int) -> None:
        if self._progress is None or self._task_ids is None:
            return
        for i, task_id in enumerate(self._task_ids):
            if i < idx:
                icon = self.DONE
            elif i == idx:
                icon = self.RUNNING
            else:
                icon = self.PENDING
            self._progress.update(
                task_id,
                description=f"[{icon}] {self._labels[i]}",
            )

    def start(self) -> None:
        self._render(self._idx)

    def complete(self) -> None:
        """Mark the current stage done and advance to the next."""
        self._idx += 1
        self._render(self._idx)


@contextmanager
def multistage(state: OutputState, stages: list[str]) -> Iterator[_MultistageHandle]:
    """Multi-stage indicator for pipelines.

    Usage:
        with multistage(state, ["Load", "Profile", "Score"]) as ms:
            do_load()
            ms.complete()
            do_profile()
            ms.complete()
            do_score()
    """
    if _disabled(state) or not stages:
        yield _MultistageHandle(None, None, stages)
        return
    progress = Progress(
        TextColumn("{task.description}"),
        TimeElapsedColumn(),
        console=state.err_console,
        transient=True,
    )
    with progress:
        task_ids = [progress.add_task(f"[ ] {label}", total=None) for label in stages]
        handle = _MultistageHandle(progress, task_ids, stages)
        handle.start()
        yield handle


class RunProgressHandle:
    """The live line of a running `decoy run`, fed by engine progress events.

    It reads only the engine's value-free fields (phase name, table name, status, rows done and
    rate) and renders them on the stderr console; it never writes to stdout.
    """

    def __init__(self, progress: Progress | None, task_id: TaskID | None, base: str) -> None:
        self._progress = progress
        self._task_id = task_id
        self._base = base
        self.description = base

    def on_event(self, event: object) -> None:
        kind = getattr(event, "kind", None)
        table = getattr(event, "table", None)
        where = f" ({table})" if table else ""
        if kind == "phase":
            name = getattr(event, "name", None) or getattr(event, "phase", None) or "work"
            self.description = f"{self._base} {name}{where}"
        elif kind == "rate":
            done = getattr(event, "rows_done", 0)
            rate = getattr(event, "rows_per_sec", 0.0)
            self.description = f"{self._base} {done:,} rows{where}, {rate:,.0f} rows/s"
        else:
            return
        if self._progress is not None and self._task_id is not None:
            self._progress.update(self._task_id, description=self.description)


@contextmanager
def run_progress(state: OutputState, message: str) -> Iterator[RunProgressHandle]:
    """A spinner whose text follows the run's phase and rate events (stderr only).

    Suppressed like `spinner`: in quiet mode or when stderr is not a terminal the handle still
    accepts events and renders nothing.
    """
    if _disabled(state):
        yield RunProgressHandle(None, None, message)
        return
    progress = Progress(
        SpinnerColumn(spinner_name="dots"),
        TextColumn("[info]{task.description}[/info]"),
        TimeElapsedColumn(),
        console=state.err_console,
        transient=True,
    )
    with progress:
        task_id = progress.add_task(message, total=None)
        yield RunProgressHandle(progress, task_id, message)


def memory_fit_notice(state: OutputState) -> Callable[[object], None]:
    """A progress consumer that prints the memory-fit notice on stderr the moment it arrives.

    The run can be killed for memory right after the engine sends it, so the line cannot wait for
    the run card. It prints when stderr is not a terminal too (the spinner is off there, this
    line is not). The engine reads the three byte counts out of the event's reason record and
    mints them as slots; the line names no table and no value (F31). It prints in default and `--json`
    mode (stderr only, so stdout stays one document); only `--quiet` silences it, and an `--all`
    child hears that through the environment (`run_all_quiet`).
    """
    from decoy_engine.reasons import route

    code = str(route.FK_SEQUENTIAL_FIT_UNVERIFIED)

    def on_event(event: object) -> None:
        if state.mode is OutputMode.quiet or run_all_quiet():
            return
        if getattr(event, "kind", None) != "warning" or getattr(event, "code", None) != code:
            return
        slots = memory_fit_slots(getattr(event, "reason", None))
        if slots is None:
            return
        lower, budget, host = slots
        from decoy_engine.safe_output import SafeText

        text = SafeText.literal_template(
            "Memory fit not proven: lower bound {lower} bytes, budget {budget} bytes, "
            "host limit {host} bytes. The run continues.",
            counts={"lower": lower, "budget": budget, "host": host},
        )
        state.err_console.print(
            render(checked(text, site="ui.progress.memory_fit_notice")),
            markup=False,
            highlight=False,
            soft_wrap=True,
        )

    return on_event
