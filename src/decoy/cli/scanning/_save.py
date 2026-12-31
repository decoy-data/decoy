"""`decoy scan --save` and `--output-detail`: keep a scan in the project library.

`--save` stores the value-free `scan-set/v1` core as one `scan-set` record. A saved record keeps
field names, so a field name must never come from a row of the file: a first data row taken as a
header would put cell values into the record (plan 1.1a 8.2). The rule does not guess whether a
header "looks like data". `check_savable` accepts a source only when its names are declared:
Parquet and fixed-width always, a delimited file only as `--no-header --column-names`, and nothing
that is not a local file. It runs once, on the resolved descriptors, before any file is read.

`--output-detail` writes the value-bearing per-table detail (top values, min, max) into protected
library scratch, kept 24 hours, never next to `--output`. It is refused before any read when the
library is off.

Every write goes through the `decoy.cli.library` facade (`store_scan_set`, `Library.scratch`).
Options are declared here, as `--detectors` and `--ner-model` are, so `scan.py` only wires them.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.io import LayoutError, mint_invocation_id
from decoy.cli.scanning import _scan_text
from decoy.cli.scanning._engine_call import ScanUsageError, core_bytes, detail_document
from decoy.safe_url import Locator
from decoy.ui.card import print_next
from decoy.ui.output import OutputMode, OutputState, emit_error
from decoy.ui.theme import hint, success, warn

if TYPE_CHECKING:
    from decoy_engine import ScanSet

    from decoy._safe_messages import SafeText
    from decoy.cli.library import Library, ScratchAllocation

SAVE_OPTION: Any = typer.Option(
    False,
    "--save",
    help=(
        "Keep the value-free scan as a record in the project library (`decoy library list`). "
        "Local files only. A delimited file needs --no-header --column-names, because a saved "
        "record never takes field names from a row of the file."
    ),
)
LIBRARY_OPTION: Any = typer.Option(
    None,
    "--library",
    metavar="DIR",
    help="Library folder for --save and --output-detail (default: the project's .decoy).",
)
OUTPUT_DETAIL_OPTION: Any = typer.Option(
    False,
    "--output-detail",
    help=(
        "Also write the per-table detail, which can hold cell values, to protected library "
        "scratch. The path is printed; the file is removed after 24 hours."
    ),
)

DETAIL_FILE = "scan-detail.json"

_SELF_DECLARING = frozenset({"parquet", "fixed_width"})


def check_savable(descriptors: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse (`ScanUsageError`) unless no column name of any source comes from a row of a file.

    The one predicate for saving a scan; a command that saves a scan calls it before it reads.
    Fails closed: a source this rule does not name is refused.
    """
    for source in descriptors.values():
        if source.get("type") != "file":
            raise ScanUsageError(*_scan_text.save_not_local())
        fmt = source.get("format")
        if fmt in _SELF_DECLARING:
            continue
        if fmt == "csv" and source.get("has_header") is False and source.get("column_names"):
            continue
        raise ScanUsageError(*_scan_text.save_needs_names())


def relative_to_project(core: Mapping[str, Any], base: Path) -> dict[str, Any]:
    """A copy of the core whose table source paths are relative to the project folder `base`.

    A record is read on other machines, so it keeps no absolute path (LIB plan LL8). A path with
    no relative form (another drive on Windows) stays as it is.
    """
    from decoy_engine.config import SOURCE_PATH_FIELDS

    out: dict[str, Any] = dict(core)
    tables = []
    for table in core.get("tables") or ():
        descriptor = dict(table.get("descriptor") or {})
        for name in SOURCE_PATH_FIELDS:
            value = descriptor.get(name)
            if isinstance(value, str) and Path(value).is_absolute():
                try:
                    descriptor[name] = Path(os.path.relpath(value, base)).as_posix()
                except ValueError:
                    pass
        tables.append({**table, "descriptor": descriptor})
    out["tables"] = tables
    return out


def _write_failed() -> str:
    from decoy_engine.reasons import warning  # lazy: `decoy --help` must not load the engine

    code_: str = warning.LIBRARY_WRITE_FAILED
    return code_


def _shown(path: Path) -> str:
    """A folder or file as it may be printed: the one safe-location renderer."""
    return str(Locator(str(path)))


@dataclass(frozen=True)
class SaveOutcome:
    """What `--save` and `--output-detail` did; `to_json` is the `--json` `library` member."""

    status: str  # saved | skipped | failed
    root: Path | None = None
    record_id: str | None = None
    code: str | None = None
    detail: Path | None = None

    def to_json(self) -> dict[str, str]:
        out = {"status": self.status}
        if self.root is not None:
            out["root"] = _shown(self.root)
        if self.record_id is not None:
            out["record_id"] = self.record_id
        if self.code is not None:
            out["code"] = self.code
        if self.detail is not None:
            out["detail"] = _shown(self.detail)
        return out

    def say(self, state: OutputState, *, to_stderr: bool = False) -> None:
        """The success lines under the card; a failure was already warned about."""
        if state.mode is OutputMode.quiet:
            return
        console = state.err_console if to_stderr else state.console
        if self.record_id is not None:
            console.print(success("Saved:"), f"scan record {self.record_id[:19]}", markup=False)
            print_next(
                console,
                "after saving the same tables again, decoy scan diff --latest (with the same "
                "--library and --project, and --table NAME when the scan holds several tables)",
            )
        if self.detail is not None:
            console.print(
                hint("Detail (holds cell values, removed in 24 hours):"),
                _shown(self.detail),
                markup=False,
            )


@dataclass(frozen=True)
class ScanSaveRequest:
    """The three save options of one `decoy scan`. `library` is the raw `--library` text."""

    save: bool = False
    library: str | None = None
    detail: bool = False
    project: Path | None = None  # `--project` or `DECOY_PROJECT`, from `explicit_project(ctx)`

    @property
    def active(self) -> bool:
        return self.save or self.detail

    def check(self, descriptors: Mapping[str, Mapping[str, Any]]) -> None:
        """Refuse a `--save` of a source whose names come from a row of the file
        (`ScanUsageError`). Needs no folder, so it runs with the other argument checks."""
        if self.save:
            check_savable(descriptors)

    def open(self, state: OutputState) -> ScanSaving | None:
        """Resolve the library and take the detail folder, before any file is read or written.
        None when no save option was given. A refusal exits with the usage code."""
        if not self.active:
            return None
        root, problem = _resolve(self.library, self.project)
        project, project_problem = (
            _project_folder(self.project) if self.save and root else (None, None)
        )
        problem = problem or project_problem
        if not self.detail:
            return ScanSaving(self, root, problem, project=project)
        failure = _scan_text.detail_off() if root is None else None
        library = allocation = None
        if root is not None:
            library, allocation, holding, failure = _take_detail(root)
        if failure is not None or library is None or allocation is None:
            emit_error(
                state,
                "scan",
                failure or _scan_text.detail_failed(None),
                hint=_scan_text.detail_off_hint(),
            )
            raise typer.Exit(code=EXIT_INPUT)
        return ScanSaving(self, root, problem, library, allocation, project, holding)


def _take_detail(
    root: Path,
) -> tuple[Library | None, ScratchAllocation | None, contextlib.ExitStack | None, SafeText | None]:
    """(library, folder, its hold, None), or (None, None, None, a fixed message with the error
    code). The hold marks the folder as in use until the detail is written or discarded."""
    from decoy.cli.library import DETAIL_OWNER, KEPT_TTL, LibraryError, open_library

    code_: str | None = None
    holding = contextlib.ExitStack()
    try:
        library = open_library(root)
        allocation = library.scratch(DETAIL_OWNER, mint_invocation_id(), ttl=KEPT_TTL)
        return library, holding.enter_context(allocation), holding, None
    except LibraryError as exc:
        code_ = exc.code
    except OSError:
        code_ = _write_failed()
    return None, None, None, _scan_text.detail_failed(code_)


def _project_folder(explicit: Path | None) -> tuple[Path | None, str | None]:
    """The project folder record paths are relative to, found the way every command finds it
    (the global `--project` or `DECOY_PROJECT` as `explicit`, else the marker walk from the current folder), and not
    from where the library sits: `--library` and `DECOY_LIBRARY` may point anywhere."""
    from decoy.cli.io import find_project

    try:
        return find_project(None, explicit).root, None
    except LayoutError as exc:
        return None, str(getattr(exc, "code", "layout"))


def _resolve(flag: str | None, project: Path | None) -> tuple[Path | None, str | None]:
    """(root, None), (None, None) when the library is off, or (None, code) when it cannot be used."""
    from decoy.cli.library import LibraryError, resolve_root

    try:
        found = resolve_root(flag=flag, project=project)
    except LayoutError as exc:
        return None, str(getattr(exc, "code", "layout"))
    except LibraryError as exc:
        return None, exc.code
    return (found.path, None) if found.records else (None, None)


@dataclass(frozen=True)
class ScanSaving:
    request: ScanSaveRequest
    root: Path | None
    problem: str | None = None
    library: Library | None = None
    detail: ScratchAllocation | None = None  # taken before the scan, written after it
    project: Path | None = None  # the base of the record's source paths
    holding: contextlib.ExitStack | None = None  # keeps `detail` marked as in use

    def discard(self) -> None:
        """The scan failed: remove the detail folder taken for it (best effort)."""
        if self.library is not None and self.detail is not None:
            self.library.delete_scratch(self.detail.path)
        self._let_go()

    def _let_go(self) -> None:
        if self.holding is not None:
            self.holding.close()

    def persist(self, state: OutputState, core: Mapping[str, Any], result: ScanSet) -> SaveOutcome:
        """Write what was asked, after every table scanned. A failed record save warns and keeps
        the exit code (plan 4.17); a failed detail write is a runtime failure (exit 3)."""
        detail = self._write_detail(state, result) if self.detail is not None else None
        if not self.request.save:
            return SaveOutcome("skipped", self.root, detail=detail)
        if self.root is None or self.project is None:
            status = "failed" if self.problem is not None else "skipped"
            note = "the scan record was not saved" + (
                "" if self.problem is not None else " (the library is off)"
            )
            self._warn(state, self.problem, note)
            return SaveOutcome(status, None, None, self.problem, detail)
        from decoy.cli.library import store_scan_set

        stored = store_scan_set(
            relative_to_project(core, self.project),
            root=self.root,
            invocation_id=mint_invocation_id(),
        )
        if stored.status != "stored":
            self._warn(state, stored.code, "the scan record was not saved in the library")
            return SaveOutcome("failed", self.root, None, stored.code, detail)
        return SaveOutcome("saved", self.root, stored.scan, None, detail)

    def _write_detail(self, state: OutputState, result: ScanSet) -> Path:
        from decoy.cli.library import LibraryError

        assert self.detail is not None
        failure: str | None = None
        try:
            self.detail.write(DETAIL_FILE, core_bytes(detail_document(result)))
        except LibraryError as exc:
            failure = exc.code
        except OSError:
            failure = _write_failed()
        if failure is not None:
            self.discard()
            emit_error(
                state,
                "scan",
                _scan_text.detail_not_written(),
                code=failure,
            )
            raise typer.Exit(code=EXIT_RUNTIME)
        self._let_go()
        return self.detail.path / DETAIL_FILE

    @staticmethod
    def _warn(state: OutputState, code_: str | None, note: str) -> None:
        # Not gated on --quiet: a warning about a lost record is not chatter.
        label = f"{code_}: " if code_ else ""
        state.err_console.print(warn("warning:"), f"{label}{note}", markup=False)
