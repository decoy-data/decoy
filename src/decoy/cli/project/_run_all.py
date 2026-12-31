"""`decoy run` with no argument, and `decoy run --all`.

No argument picks the project's one pipeline. `--all` runs every pipeline of the project, each
in its own process (`python -c <entry point> --project ROOT run YAML --json ...`), so engine state, the
logger and memory limits never carry from one pipeline to the next and each child's exit code
keeps its single-run meaning. `--project` goes to each child so it places outputs exactly as
this process resolved the project. The run goes on after a failure.

The summary exit code is the first of `exit_codes.PRECEDENCE` (5, 3, 2, 1, 6, 4, 7, 0, the
order `decoy ci check` uses across checks) that any child produced: refused for capacity, failed
to finish, wrong command line, refused for input, partly delivered, then finished with findings
or warnings. A child that
exits 6 keeps it. A child that exits outside 0 to 7 (130 included), is killed by a signal (a
negative code), or prints `--json` output that is not one object counts as 3, so a crashed
pipeline never reads as clean. Ctrl-C, SIGHUP or SIGTERM at this process stops the fan-out: the
running child is told to stop and waited for, no further child starts, and the exit is 130, 129 or
143 (`decoy.ui.stop_signals`).

Nothing here prints a row value: messages name pipelines, folders and exit codes only. This
module never imports the run package, which calls it.
"""

from __future__ import annotations

import functools
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import typer
from rich.table import Table

from decoy._safe_messages import render, text_of
from decoy.cli.exit_codes import (
    EXIT_FINDINGS,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_RUNTIME,
    PRECEDENCE,
    is_stop_exit,
    outcome_word,
)
from decoy.cli.io import (
    PROJECT_NOT_FOUND,
    LayoutError,
    Phrase,
    PipelineEntry,
    PipelineRef,
    Project,
    explicit_project,
    explicit_via,
    find_project,
    list_pipelines,
    member_ref,
)
from decoy.cli.project import _init_text
from decoy.ui import stdout_guard, stop_signals
from decoy.ui.output import OutputMode, OutputState, emit_error, emit_json
from decoy.ui.stop_signals import run_child
from decoy.ui.usage_text import TypedBadParameter, safe_text_class

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

_RUN_CODES = frozenset(PRECEDENCE)


def _fail(
    state: OutputState,
    message: SafeText,
    *,
    code: str | None = None,
    hint: SafeText | None = None,
) -> NoReturn:
    emit_error(state, "run", message, code=code, hint=hint)
    raise typer.Exit(code=EXIT_INPUT)


def _project_or_fail(state: OutputState, ctx: typer.Context) -> tuple[Project, list[PipelineEntry]]:
    """The selected project and its pipelines, or exit 1 with the registry message."""
    try:
        project = find_project(None, explicit_project(ctx))
        if project.implicit:
            raise PROJECT_NOT_FOUND.error(where=Phrase.CURRENT_FOLDER)
        return project, list_pipelines(project)
    except LayoutError as exc:
        failure = exc
    _fail(state, text_of(failure), code=failure.code)


def _members_or_fail(state: OutputState, project: Project) -> list[PipelineEntry]:
    """The project's members, or exit 1 with the layout code (a folder with both file kinds)."""
    try:
        return list_pipelines(project)
    except LayoutError as exc:
        failure = exc
    _fail(state, text_of(failure), code=failure.code)


def only_pipeline(state: OutputState, ctx: typer.Context) -> PipelineRef:
    """The one pipeline of the selected project, for `decoy run` with no argument.

    No project is the missing-argument usage error (exit 2) with a hint. A project with none or
    with several pipelines exits 1; several are listed so the user can name one.
    """
    try:
        project = find_project(None, explicit_project(ctx), via=explicit_via(ctx))
    except LayoutError as exc:
        failure = exc
    else:
        failure = None
    if failure is not None:
        _fail(state, text_of(failure), code=failure.code)
    if project.implicit:
        raise TypedBadParameter(
            lambda: safe_text_class().const(
                "Missing argument 'CONFIG'. Name a pipeline or give its path, or run inside a "
                "project (see --project DIR) that has exactly one pipeline."
            ),
            ctx=ctx,
            param_hint="'CONFIG'",
        )
    entries = _members_or_fail(state, project)
    if not entries:
        message, hint = _init_text.no_pipelines()
        _fail(state, message, hint=hint)
    if len(entries) > 1:
        message, hint = _init_text.several_pipelines([e.name for e in entries])
        _fail(state, message, hint=hint)
    if state.mode is OutputMode.default:
        state.err_console.print(f"Running the only pipeline: {entries[0].name}", markup=False)
    try:
        return replace(member_ref(project, entries[0].name), only_member=True)
    except LayoutError as exc:
        failure = exc
    _fail(state, text_of(failure), code=failure.code)


def _settled(returncode: int | None, payload: object) -> int | None:
    """The run code a child had reached before it was stopped: it exits by the signal and its
    report says how the run ended. That report is its receipt."""
    if returncode is None or not is_stop_exit(returncode) or not isinstance(payload, dict):
        return None
    result = payload.get("result")
    code = result.get("exit_code") if isinstance(result, dict) else None
    return code if code in _RUN_CODES else None


def _effective(returncode: int | None, payload: object) -> int:
    """The exit code to count for one child: its own when it is a run code and its JSON parsed,
    else the code it had settled before a stop."""
    if not isinstance(payload, dict) or returncode is None:
        return EXIT_RUNTIME
    if returncode in _RUN_CODES:
        return returncode
    settled = _settled(returncode, payload)
    return EXIT_RUNTIME if settled is None else settled


def _parse(stdout: str | None) -> object:
    try:
        return json.loads(stdout or "")
    except ValueError:
        return None


def _record(name: str, returncode: int | None, payload: object) -> tuple[int, dict]:
    """One child's exit code and record. `returncode` is None when it could not be started."""
    code = _effective(returncode, payload)
    settled = _settled(returncode, payload)
    stopped = stop_signals.received() is not None and returncode is not None
    if stopped and is_stop_exit(returncode) and code == EXIT_RUNTIME and settled is None:
        code = returncode  # told to stop by this process: cancelled, not failed
    reported = code != EXIT_RUNTIME or code == returncode or settled is not None
    if isinstance(payload, dict) and reported:
        return code, {**payload, "name": name, "exit_code": code}
    return code, {
        "command": "run",
        "status": outcome_word(code),
        "name": name,
        "exit_code": code,
        "error": (
            f"The run of {name} could not be started."
            if returncode is None
            else f"The run of {name} did not finish cleanly (process status {returncode})."
        ),
    }


def _delivered(record: Mapping) -> bool:
    """Whether a child's document confirms its delivery. It shows a table's path only for a
    confirmed receipt (never an uncertain one), and a preview delivers nothing."""
    tables = record.get("tables")
    if record.get("preview") or not isinstance(tables, list) or not tables:
        return False
    return all(isinstance(t, dict) and t.get("path") for t in tables)


def _summary_code(codes: Sequence[int]) -> int:
    return next(code for code in PRECEDENCE if code in codes)


# `-m decoy` would put the current folder first on the import path, so a `decoy.py` or a
# `decoy/` package inside a project would replace the installed CLI. A `PYTHONPATH` of `.` or of
# the project folder does the same, so the boot drops every path entry that resolves to the
# working folder or to the project root (argv[2], after `--project`) and then runs the same
# entry point (`decoy:_console_script`, which handles a stop before the heavy imports). `-I` would also drop `PYTHONPATH` and other variables a
# child needs, so the environment passes through. The child takes its stops from the parent
# (`obey_parent`).
_CHILD_BOOT = (
    "import os, sys\n"
    "bad = {os.path.realpath(os.getcwd()), os.path.realpath(sys.argv[2])}\n"
    "sys.path[:] = [p for p in sys.path if os.path.realpath(p or '.') not in bad]\n"
    "from decoy.ui.stop_signals import obey_parent\n"
    "obey_parent()\n"
    "from decoy import _console_script\n"
    "_console_script()\n"
)


def _child(root: Path, entry: PipelineEntry, flags: Sequence[str], env: Mapping[str, str]):
    cmd = [sys.executable, "-c", _CHILD_BOOT, "--project", str(root)]
    cmd += ["run", str(entry.yaml), "--json", *flags]
    return run_child(cmd, env={**os.environ, **env})


def _fan_out(
    state: OutputState,
    root: Path,
    entries: Sequence[PipelineEntry],
    flags: Sequence[str],
    env: Mapping[str, str],
) -> tuple[list[dict], list[tuple[str, int, str]]]:
    """Run the pipelines in turn: one record and one table row for each that ran. A stop ends the
    fan-out and keeps what the finished children said."""
    records: list[dict] = []
    rows: list[tuple[str, int, str]] = []
    try:
        for position, entry in enumerate(entries, start=1):
            if stop_signals.received() is not None:
                break
            if state.mode is OutputMode.default:
                line = f"Running pipeline {entry.name} ({position} of {len(entries)})"
                state.err_console.print(line, markup=False)
            returncode: int | None = None
            stdout: str | None = None
            try:
                done = _child(root, entry, flags, env)
                returncode, stdout = done.returncode, done.stdout
            except OSError:
                pass  # a child that cannot start counts as 3 below; the text is dropped
            with stop_signals.deferred():  # a record and its row are added together
                code, record = _record(entry.name, returncode, _parse(stdout))
                records.append(record)
                rows.append((entry.name, code, str(record.get("output_dir", "-"))))
    except KeyboardInterrupt:
        if stop_signals.received() is None:  # not a stop signal: the caller's to handle
            raise
    return records, rows


def _exit_summary(rows: Sequence[tuple[str, int, str]]) -> int:
    """The first code of the precedence; the signal's when this process was stopped, whatever
    its children say."""
    stopped = stop_signals.received()
    if stopped is not None:
        return 128 + stopped
    return _summary_code([code for _, code, _ in rows])


def _render(
    state: OutputState, rows: list[tuple[str, int, str]], code: int, not_run: Sequence[str]
) -> None:
    table = Table("Pipeline", "Exit", "Run folder")
    for name, exit_code, folder in rows:
        table.add_row(name, str(exit_code), folder)
    state.console.print(table)
    bad = sum(1 for _, c, _ in rows if c != EXIT_OK)
    if is_stop_exit(code):
        skipped = ", ".join(not_run) or "none"
        state.console.print(f"Stopped. Not run: {skipped}.", markup=False)
    elif bad == 0:
        state.console.print(f"All {len(rows)} pipelines exited 0.", markup=False)
    else:
        line = f"{bad} of {len(rows)} pipelines exited non-zero. Exit code {code}."
        state.console.print(line, markup=False)


def _summary_text(rows: Sequence[tuple[str, int, str]], code: int) -> SafeText:
    """The one summary of a failed `--all`, for the document and the quiet line. With findings as
    the summary no pipeline failed in another way; else a child with findings has not failed."""
    found = code == EXIT_FINDINGS
    count = sum(1 for _, child, _ in rows if child and (found or child != EXIT_FINDINGS))
    words = _init_text.pipelines_with_findings if found else _init_text.pipelines_failed
    return words(count, len(rows))


def _failure_text(
    rows: Sequence[tuple[str, int, str]], summary: int, not_run: Sequence[str], total: int
) -> SafeText:
    if is_stop_exit(summary):
        return _init_text.pipelines_stopped(len(not_run), total)
    return _summary_text(rows, summary)


def _aggregate(
    records: list[dict], rows: Sequence[tuple[str, int, str]], not_run: list[str], total: int
) -> dict:
    """The `--json` document of a fan-out as it stands now."""
    summary = _exit_summary(rows)
    body: dict = {
        "command": "run",
        "status": outcome_word(summary),
        "pipelines": records,
        "exit_code": summary,
    }
    if not_run:
        body["not_run"] = not_run
    if is_stop_exit(summary):
        from decoy_engine import reasons  # loaded only for a stopped command

        body["code"] = str(reasons.decoy.RUN_CANCELLED)
    if summary != EXIT_OK:
        body["error"] = render(_failure_text(rows, summary, not_run, total))
    return body


def run_all(
    state: OutputState,
    ctx: typer.Context,
    *,
    flags: Sequence[str],
    env: Mapping[str, str],
) -> NoReturn:
    """Run every pipeline of the selected project and exit with the summary code.

    `flags` and `env` are what each child gets besides the fixed command. A pipeline name or a
    flag that names one file is refused earlier, by the flag-rule table.
    """
    project, entries = _project_or_fail(state, ctx)
    if not entries:
        message, hint = _init_text.no_pipelines()
        _fail(state, message, hint=hint)
    records, rows = _fan_out(state, project.root, entries, flags, env)
    not_run = [entry.name for entry in entries[len(records) :]]
    with stop_signals.writing_document():  # the receipts are not given up to a stop now
        done = not not_run and all(code == EXIT_OK for _, code, _ in rows)
        if done and all(map(_delivered, records)):  # every pipeline asked for, confirmed
            stdout_guard.note_outputs_published()
        if state.mode is OutputMode.json:  # decided when the first byte is about to go out
            emit_json(state, functools.partial(_aggregate, records, rows, not_run, len(entries)))
        summary = _exit_summary(rows)
        if state.mode is OutputMode.default:
            _render(state, rows, summary, not_run)
        elif state.mode is OutputMode.quiet and summary != EXIT_OK:
            emit_error(state, "run", _failure_text(rows, summary, not_run, len(entries)))
    raise typer.Exit(code=summary)
