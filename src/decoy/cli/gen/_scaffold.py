"""`decoy init <csv> --preset generate`: fit a snapshot from a CSV and write a generate config.

The snapshot and the config are one unit. The pair is validated from a temporary folder with the
same relative layout first, then `publish_init_files` (the init choke point) publishes both: a failure on
either replace restores the old files or removes the new ones. Source patterns: dbt init
(scaffold, then the user edits) and the stage-then-rename discipline in `_atomic.py`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import typer
import yaml

from decoy import _atomic, _mask_secret_guidance
from decoy._atomic_batch import LocalTarget
from decoy._config_file import load_pipeline
from decoy._resources import ResourceError, read_fit_max_rows
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.gen import _scaffold_text as _text
from decoy.cli.gen._fit import FitSourceError, fit_exact_snapshot
from decoy.cli.io import side_file_name
from decoy.cli.project import (
    confirm_overwrites,
    guard_init_outputs,
    init_text,
    publish_init_files,
)
from decoy.operands import TABLE_NAME_REFUSED, operand_refused, operand_text
from decoy.safe_url import path_arg
from decoy.ui.output import OutputMode, OutputState, emit_error, emit_json
from decoy.ui.theme import code, hint, success

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import FallbackText, SafeText

_STDOUT = "-"
_NAME_OK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SHOWN_FINDINGS = 3
# The header comments carry the CSV name and the config path, so a line break in either would
# end the comment and put the rest into the YAML. Any C0 control or DEL is refused up front,
# and so are NEL, LINE SEPARATOR and PARAGRAPH SEPARATOR, which PyYAML also reads as line breaks.
_CONTROL = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")


class ScaffoldInvalid(Exception):
    """The candidate pair does not validate. `messages` hold names and locations only."""

    def __init__(self, messages: list[SafeText]) -> None:
        super().__init__("scaffold failed validation")
        self.messages = messages


@dataclass(frozen=True)
class _Changes:
    """What the config needs beyond one statistical column per fitted column."""

    opt_in: tuple[str, ...] = ()  # columns that need the real-categories opt-in
    placeholders: tuple[str, ...] = ()  # columns whose values the snapshot withholds


class _Rewrite(Exception):
    """The gate asks for other `changes` than the candidate config was built with."""

    def __init__(self, changes: _Changes) -> None:
        super().__init__("the scaffold needs another config")
        self.changes = changes


def _quoted(columns: list[str]) -> str:
    """Column names for a comment or message: JSON-quoted, so a line break cannot get through."""
    return ", ".join(json.dumps(c) for c in columns)


def notice_for(columns: list[str], config: Path) -> str:
    """The text for the CLI output and the YAML header. Names only, never values."""
    return (
        f"column(s) {_quoted(columns)} hold category values from the CSV. {config} is written, "
        "but `decoy run` refuses it until you add `allow_real_categories: true` to those "
        "columns (the output may then repeat CSV values) or change their type "
        "(decoy explain generation)."
    )


@dataclass(frozen=True)
class Layout:
    """Where the scaffold's two files go, and the relative names the config uses."""

    config: Path
    snapshot: Path
    source_name: str
    snapshot_name: str
    target_name: str
    table: str


def layout_for(csv: Path, out: Path) -> Layout:
    """The snapshot sits beside the config and the config names it relative to itself."""
    stem = csv.stem
    table = stem if _NAME_OK.fullmatch(stem) else (re.sub(r"\W", "_", stem) or "data")
    if not _NAME_OK.fullmatch(table):
        table = f"t_{table}"
    snapshot_name = side_file_name("snapshot", stem)
    return Layout(
        config=out,
        snapshot=out.parent / snapshot_name,
        source_name=csv.name,
        snapshot_name=snapshot_name,
        target_name=f"{stem}.synthetic.csv",
        table=table,
    )


def placeholder_notice(columns: list[str]) -> str:
    """The text for a column written as a fixed placeholder. Names only."""
    return (
        f"the snapshot withholds the values of column(s) {_quoted(columns)}: they are written "
        "as `type: constant` with the text REDACTED. Choose another generator type where you "
        "need other values (decoy explain generation)."
    )


def _notices(changes: _Changes, config: Path) -> list[str]:
    notices = []
    if changes.placeholders:
        notices.append(placeholder_notice(list(changes.placeholders)))
    if changes.opt_in:
        notices.append(notice_for(list(changes.opt_in), config))
    return notices


def build_config(
    layout: Layout, snapshot: dict[str, Any], rows: int, changes: _Changes = _Changes()
) -> str:
    """The YAML text: one statistical column per fitted column, in file order, but a fixed
    placeholder for a column in `changes.placeholders`."""
    columns: list[dict[str, Any]] = []
    for name in snapshot["columns"]:
        if name in changes.placeholders:
            columns.append({"name": name, "type": "constant", "value": "REDACTED"})
        else:
            columns.append(
                {"name": name, "type": "statistical", "snapshot_file": layout.snapshot_name}
            )
    body = {
        "version": 2,
        "global_settings": {"seed": 42},
        "tables": [{"name": layout.table, "row_count": rows, "generate_columns": columns}],
        "targets": {
            layout.table: {"type": "file", "format": "csv", "path": layout.target_name},
        },
    }
    header = (
        "# Decoy generate scaffold.\n"
        f"# Fitted from {layout.source_name} by `decoy init`; the shape comes from the "
        "snapshot beside this file.\n"
        + "".join(f"# NOTICE: {text}\n" for text in _notices(changes, layout.config))
        + f"# Next: {_mask_secret_guidance.validate_command(str(layout.config))}\n"
        + f"# Then: decoy run {path_arg(str(layout.config))}  (add --rows 5 to preview first)\n\n"
    )
    return header + yaml.safe_dump(body, sort_keys=False)


def _validate_pair(config_text: str, staged_snapshot: Path) -> _Changes:
    """Run the pre-run gate on the candidate config against the staged snapshot.

    Returns the columns the gate refuses for one of two reasons that the scaffold answers itself,
    read from the structured finding (code, and the column from its config path): the
    real-categories opt-in, and values that the snapshot withholds. Any other error raises
    `ScaffoldInvalid`.

    The staged file is the sibling layout: it sits beside the destination, owner-only, and
    holds the exact bytes about to be published. The copy of the config the gate reads names
    it by absolute path; the published config names the snapshot relative to itself.
    """
    from decoy_engine.reasons import plan as plan_reasons

    from decoy.cli.gate import GateRoute, run_gate_on_config

    candidate = staged_snapshot.parent / "pipeline.yaml"
    raw = load_pipeline(candidate, text=config_text).config
    for column in raw["tables"][0]["generate_columns"]:
        if column["type"] == "statistical":
            column["snapshot_file"] = str(staged_snapshot)
    result = run_gate_on_config(raw, candidate, GateRoute.PLAIN)
    prefix = f"tables.{raw['tables'][0]['name']}.generate_columns."
    opt_in: list[str] = []
    placeholders = [
        c["name"] for c in raw["tables"][0]["generate_columns"] if c["type"] == "constant"
    ]
    others = []
    for finding in result.findings:
        if finding.severity != "error":
            continue
        where = finding.logical_path or finding.lookup_text or ""
        answered = {
            plan_reasons.STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED: opt_in,
            plan_reasons.STATISTICAL_SNAPSHOT_VALUES_REDACTED: placeholders,
        }.get(finding.code)
        if answered is None or not where.startswith(prefix):
            others.append(finding)
        else:
            answered.append(where.removeprefix(prefix))
    if others:
        raise ScaffoldInvalid([_text.finding_text(f) for f in others])
    return _Changes(tuple(opt_in), tuple(placeholders))


def _fail(
    state: OutputState, text: SafeText | FallbackText, hint_text: SafeText | None = None
) -> NoReturn:
    """Print a usage error in the active mode and exit 1. Files and column names only."""
    emit_error(state, "init", text, hint=hint_text or None)
    raise typer.Exit(code=EXIT_INPUT)


def _new_folders(folder: Path) -> list[Path]:
    """The folders of `folder`'s path that do not exist yet, outermost first."""
    missing = []
    probe = folder
    while not probe.exists() and probe != probe.parent:
        missing.append(probe)
        probe = probe.parent
    return missing[::-1]


def scaffold_generate(
    state: OutputState, csv: Path, out: Path, *, yes: bool, inputs: Sequence[Path]
) -> None:
    """Fit `csv`, validate the pair, publish both files or neither. Exits 1 on any failure."""
    if str(out) == _STDOUT:
        _fail(state, *_text.to_stdout())
    for is_csv, path in ((True, csv), (False, out)):
        if _CONTROL.search(str(path)):
            _fail(state, *_text.control_character(csv=is_csv))
    if operand_refused(csv):
        # Before the header, the snapshot name or the target path takes the file name.
        emit_error(state, "init", operand_text(), code=TABLE_NAME_REFUSED)
        raise typer.Exit(code=EXIT_INPUT)
    if not csv.is_file():
        _fail(state, init_text.source_missing())
    layout = layout_for(csv, out)
    # Both outputs, before the fit: the snapshot name comes from the CSV, so it can hit an input.
    guard_init_outputs(state, [layout.snapshot, layout.config], inputs)
    replace = confirm_overwrites(
        state,
        [layout.snapshot, layout.config],
        yes=yes,
        refuse_existing=lambda: _fail(
            state, init_text.output_exists(), init_text.output_exists_hint()
        ),
    )

    failure: FitSourceError | ResourceError | None = None
    try:
        fitted = fit_exact_snapshot(csv, row_limit=read_fit_max_rows())
    except (FitSourceError, ResourceError) as exc:
        failure = exc
    if failure is not None:  # raised outside the except block: no exception context
        # Both error types fall back to a `FallbackText` literal when the engine cannot load.
        _fail(state, cast("SafeText | FallbackText", failure.shown))
    snapshot_bytes = json.dumps(fitted.snapshot, indent=1).encode("utf-8")

    made = _new_folders(layout.config.parent)
    problem: AtomicWriteError | None = None
    failed = False
    atomic_code = ""
    kept: tuple[str, ...] = ()
    left: tuple[str, ...] = ()
    invalid: ScaffoldInvalid | None = None
    changes = _Changes()
    try:
        layout.config.parent.mkdir(parents=True, exist_ok=True)
        # The gate can name more columns once the first reason is answered, so it may ask twice.
        for last in (False, False, True):
            try:
                _publish_pair(
                    state,
                    layout,
                    inputs,
                    replace,
                    snapshot_bytes,
                    build_config(layout, fitted.snapshot, fitted.rows_total, changes),
                    changes,
                )
                break
            except _Rewrite as again:  # nothing was changed
                if last:
                    raise ScaffoldInvalid([]) from None
                changes = again.changes
    except ScaffoldInvalid as exc:
        invalid = exc
    except _atomic.AtomicWriteError as exc:
        problem, atomic_code = exc, exc.code
        kept, left = exc.kept, exc.left
    except OSError:
        failed = True
    # A sync failure means both files are in place, and an incomplete rollback means the old
    # data sits in a backup: neither may remove anything.
    keep_all = atomic_code in {_atomic.ATOMIC_SYNC_FAILED, _atomic.ATOMIC_ROLLBACK_INCOMPLETE}
    if (invalid is not None or failed or problem is not None) and not keep_all:
        for folder in reversed(made):
            try:
                folder.rmdir()
            except OSError:
                break
    if invalid is not None:
        _fail(state, *_text.does_not_validate(invalid.messages, _SHOWN_FINDINGS))
    if problem is not None and atomic_code == _atomic.ATOMIC_SYNC_FAILED:
        _fail(state, *_text.not_confirmed(problem, layout.config, layout.snapshot))
    if atomic_code == _atomic.ATOMIC_ROLLBACK_INCOMPLETE:
        _fail(state, *_text.rollback_incomplete(kept, left, layout.config.parent))
    if failed or problem is not None:
        _fail(state, _text.not_written(problem))

    _report(state, csv, layout, fitted.rows_total, len(fitted.snapshot["columns"]), changes)


def _publish_pair(
    state: OutputState,
    layout: Layout,
    inputs: Sequence[Path],
    replace: Collection[Path],
    snapshot_bytes: bytes,
    config_text: str,
    declared: _Changes,
) -> None:
    """Publish the snapshot and config as one unit after the gate passes on the staged pair.

    Raises `_Rewrite` (nothing changed) when the gate asks for other changes than `declared`,
    the ones `config_text` was built with.
    """

    def check(staged: list[Path]) -> None:
        changes = _validate_pair(config_text, staged[0])
        if changes != declared:
            raise _Rewrite(changes)

    publish_init_files(
        state,
        [
            LocalTarget(layout.snapshot, snapshot_bytes, private=True),
            LocalTarget(layout.config, config_text.encode("utf-8")),
        ],
        inputs,
        replace=replace,
        check=check,
    )


def _report(
    state: OutputState, csv: Path, layout: Layout, rows: int, columns: int, changes: _Changes
) -> None:
    opt_in = list(changes.opt_in)
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "init",
                "status": "ok",
                "out": str(layout.config),
                "snapshot": str(layout.snapshot),
                "source": str(csv),
                "mode": "generate-scaffold",
                "row_count": rows,
                "column_count": columns,
                **(
                    {"opt_in_columns": opt_in, "notice": notice_for(opt_in, layout.config)}
                    if opt_in
                    else {}
                ),
                **(
                    {"placeholder_columns": list(changes.placeholders)}
                    if changes.placeholders
                    else {}
                ),
            },
        )
    elif state.mode is not OutputMode.quiet:
        state.console.print()
        state.console.print(
            success("OK"), "wrote", code(str(layout.config)), "and", code(str(layout.snapshot))
        )
        state.console.print(
            hint("Next:"),
            code(_mask_secret_guidance.validate_command(str(layout.config))),
            "then",
            code(f"decoy run {path_arg(str(layout.config))} --rows 5"),
            "to preview, then",
            code(f"decoy run {path_arg(str(layout.config))}"),
            soft_wrap=True,
        )
    if state.mode is not OutputMode.json:
        for text in _notices(changes, layout.config):
            state.err_console.print(hint("notice:"), text, markup=False)
