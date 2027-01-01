"""Progress patterns -- spinner, bar, multistage, and the event-fed `decoy run` line. See
CLI_UX_GUIDE.md section 7.

All progress streams to stderr. Auto-disabled when --quiet or stderr is not
a TTY. Commands receive an `OutputState` and pass `state.err_console` (or
`state` itself) into these helpers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Iterator, cast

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
from decoy._safe_slots import count_slot, memory_fit_slots
from decoy.ui.output import OutputMode, OutputState

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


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


_GIB = 2**30


def _gigabytes(size: int) -> tuple[object, object]:
    """`size` bytes as the whole and tenth of a figure in GB, each a count slot."""
    whole, tenth = divmod((size * 10 + _GIB // 2) // _GIB, 10)
    return count_slot(whole), count_slot(tenth)


def memory_text(need: int, limit: int, *, container: bool, due: bool) -> SafeText:
    """The one memory sentence of a run, its result, a plan and `validate`. Sizes only. `due`
    is the engine's decision that the job may not fit; no way out is named."""
    from decoy_engine.safe_output import SafeText

    (need_gb, need_tenth), (limit_gb, limit_tenth) = _gigabytes(need), _gigabytes(limit)
    counts = {"n": need_gb, "nt": need_tenth, "l": limit_gb, "lt": limit_tenth}
    if container:
        text = SafeText.literal_template(
            "Memory: this job may need about {n}.{nt} GB and this container allows {l}.{lt} GB.",
            counts=counts,
        )
    else:
        text = SafeText.literal_template(
            "Memory: this job may need about {n}.{nt} GB and this computer has {l}.{lt} GB.",
            counts=counts,
        )
    if due:
        text = SafeText.literal_template(
            "{said} The run goes on, but it may be stopped before it ends.", texts={"said": text}
        )
    return cast("SafeText", text)


def memory_sentence(memory: Mapping[str, int], *, due: bool) -> str:
    """`memory_text` for the engine's `need_bytes`, `limit_bytes` and `limit_is_container`, as
    text for the terminal and the documents."""
    text = memory_text(
        memory["need_bytes"],
        memory["limit_bytes"],
        container=bool(memory["limit_is_container"]),
        due=due,
    )
    return render(checked(text, site="ui.progress.memory_text"))


def memory_event_text(event: object) -> str | None:
    """The memory sentence for the engine's notice event, or None for any other event. The sizes
    come from the event's reason record, which the engine checks."""
    from decoy_engine.reasons import route

    code = str(route.MEMORY_MAY_NOT_FIT)
    if getattr(event, "kind", None) != "warning" or getattr(event, "code", None) != code:
        return None
    record = getattr(event, "reason", None)
    if record is None or memory_fit_slots(record) is None:
        return None
    return memory_sentence(dict(cast("Any", record).context.counts), due=True)


def memory_fit_notice(state: OutputState) -> Callable[[object], None]:
    """A progress consumer that prints the memory notice on stderr the moment it arrives.

    The system can stop the job after the engine sends it, so the line cannot wait for the run
    card. It prints when stderr is not a terminal too (the spinner is off there, this line is
    not), and in default and `--json` mode (stderr only, so stdout stays one document); only
    `--quiet` silences it, and an `--all` child hears that through the environment
    (`run_all_quiet`). The sizes come from the event's reason record, which the engine checks.
    """

    def on_event(event: object) -> None:
        if state.mode is OutputMode.quiet or run_all_quiet():
            return
        if (said := memory_event_text(event)) is None:
            return
        state.err_console.print(said, markup=False, highlight=False, soft_wrap=True)

    return on_event
