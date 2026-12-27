"""The `layout.*` and `report.*` descriptors: one registry of codes and fixed, value-free messages.

Every refusal and warning of the project layout (project root, pipeline names, run folders)
is built from a `Descriptor` here. A message template names folders, files, pipeline names
and counts, never a row value, and no other module writes a `layout.*` code as a literal
(`tests/sentry/io_policy/test_layout_errors.py`). Gate findings, command errors and the CI
rule-code set all read this registry through the public `decoy.cli.io` package.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Generic, ParamSpec, Union, cast

from decoy import operands
from decoy._display import Loc
from decoy._safe_messages import (
    joined,
    loc_text,
    message_of,
    name_text,
    record_sink_miss,
    store_text,
)
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from typing import TypeAlias

    from decoy._safe_messages import SafeText

    Place: TypeAlias = "Phrase | Loc | os.PathLike[str] | SafeText | int"


@dataclass(frozen=True)
class LayoutWarning:
    """A runtime warning that never changes an exit code."""

    code: str
    message: str


class LayoutError(Exception):
    """A refusal with a registry code; the text is the descriptor's message, nothing else.

    Callers exit 1 with it (the gate and every command body use the same code and text).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InputPathRefusal(LayoutError):
    """A file or folder the command line names is missing, the wrong kind or unreadable.

    The command line is well formed and what it points at is wrong, so it exits 1 (it is a
    `LayoutError`, which `exit_code_for` maps to `EXIT_INPUT`). Built by `path_problem`, raised
    after parsing and rendered once by the crash guard through `emit_error`, so `--json` is known.
    """

    def __init__(self, error: LayoutError) -> None:
        text = message_of(error)
        super().__init__(error.code, str(text))
        store_text(self, text)


_P = ParamSpec("_P")


@dataclass(frozen=True)
class Descriptor(Generic[_P]):
    """One code with its fixed message, written once as typed text.

    `typed` builds the sentence from a literal inside a function; each parameter is annotated
    with what its slot takes (`Place`, a name as `str`, or a count as `int`), so a call that
    passes the wrong kind of operand is a mypy error. The `str` view for warnings and other
    callers comes from it.
    """

    code: str
    typed: Callable[_P, SafeText]

    def message(self, *args: _P.args, **kwargs: _P.kwargs) -> str:
        return str(self.typed(*args, **kwargs))

    def warning(self, *args: _P.args, **kwargs: _P.kwargs) -> LayoutWarning:
        return LayoutWarning(self.code, self.message(*args, **kwargs))

    def error(self, *args: _P.args, **kwargs: _P.kwargs) -> LayoutError:
        text = self.typed(*args, **kwargs)
        error = LayoutError(self.code, str(text))
        store_text(error, text)
        return error


class Phrase(Enum):
    """The fixed words a refusal can name in place of a path: a folder, a flag, a file kind.

    Each member is a closed sentence part; none holds user text. A flag is built from its
    spelling, `Phrase("--result")`, and an unknown flag raises.
    """

    PROJECT_OUT = "project_out"
    URL = "url"
    EMPTY = "empty"
    NUL_PATH = "nul_path"
    PREVIOUS_RESULT = "previous_result"
    PIPELINE_FOLDER = "pipeline_folder"
    CURRENT_FOLDER = "current_folder"
    SAMPLE_FOLDER = "sample_folder"
    ITS_RUN_FOLDER = "its_run_folder"
    RUN_FOLDER = "run_folder"
    INTEGRITY_REPORT = "integrity_report"
    RECORD_LIBRARY = "record_library"
    PIPELINE_FILE = "pipeline_file"
    UNREADABLE_CLAIM = "unreadable_claim"
    INPUT_FILE = "input_file"
    OUT_DIR = "--out-dir"
    RESULT = "--result"
    INTEGRITY_OUT = "--integrity-out"
    EVIDENCE_OUT = "--evidence-out"
    VAULT = "--vault"
    DUCKDB_SOURCE = "--duckdb-source"
    CHUNKED = "--chunked"
    QUARANTINE_ENABLED = "quarantine.enabled"
    SCAFFOLD_OUT = "-o"
    OUTPUT = "--output"
    DEBUG_LOG = "--unsafe-debug-log"
    UNCHECKED = "unchecked"

    def text(self) -> SafeText:
        from decoy_engine.safe_output import SafeText

        words = {
            Phrase.PROJECT_OUT: SafeText.const("the project's out/ folder"),
            Phrase.URL: SafeText.const("a URL"),
            Phrase.EMPTY: SafeText.const("an empty path"),
            Phrase.NUL_PATH: SafeText.const("a path with a NUL byte"),
            Phrase.PREVIOUS_RESULT: SafeText.const("a file that is not a previous run result"),
            Phrase.PIPELINE_FOLDER: SafeText.const("the pipeline's folder"),
            Phrase.CURRENT_FOLDER: SafeText.const("the current folder"),
            Phrase.SAMPLE_FOLDER: SafeText.const("the sample folder"),
            Phrase.ITS_RUN_FOLDER: SafeText.const("its run folder"),
            Phrase.RUN_FOLDER: SafeText.const("the run folder"),
            Phrase.INTEGRITY_REPORT: SafeText.const("the integrity report"),
            Phrase.RECORD_LIBRARY: SafeText.const("the record library"),
            Phrase.PIPELINE_FILE: SafeText.const("the pipeline file"),
            Phrase.UNREADABLE_CLAIM: SafeText.const("unreadable claim"),
            Phrase.INPUT_FILE: SafeText.const("an input file"),
            Phrase.OUT_DIR: SafeText.const("--out-dir"),
            Phrase.RESULT: SafeText.const("--result"),
            Phrase.INTEGRITY_OUT: SafeText.const("--integrity-out"),
            Phrase.EVIDENCE_OUT: SafeText.const("--evidence-out"),
            Phrase.VAULT: SafeText.const("--vault"),
            Phrase.DUCKDB_SOURCE: SafeText.const("--duckdb-source"),
            Phrase.CHUNKED: SafeText.const("--chunked"),
            Phrase.QUARANTINE_ENABLED: SafeText.const("quarantine.enabled"),
            Phrase.SCAFFOLD_OUT: SafeText.const("-o"),
            Phrase.OUTPUT: SafeText.const("--output"),
            Phrase.DEBUG_LOG: SafeText.const("--unsafe-debug-log"),
            Phrase.UNCHECKED: SafeText.const("a file that may be a source of the pipeline"),
        }
        return cast("SafeText", words[self])


Label = Union[Loc, Phrase]


class RawPath(os.PathLike):  # type: ignore[type-arg]
    """A path kept in the spelling the user gave. Only a few sites name one (see the sentry
    `tests/sentry/io_policy/test_layout_operands.py`); every other path is a `Path`."""

    __slots__ = ("_raw",)

    def __init__(self, raw: str) -> None:
        self._raw = raw

    def __fspath__(self) -> str:
        return self._raw


def _where(value: object) -> SafeText:
    """A place or number named in a sentence, by the type of the operand: fixed text, a
    `Phrase`, a count, a location, or a path through the path rule. Anything else, a plain `str`
    included, is a sink miss: strict checks raise, production shows `<withheld>`."""
    from decoy_engine.safe_output import SafeText

    if type(value) is SafeText:
        return value
    if isinstance(value, Phrase):
        return value.text()
    if type(value) is int:
        return cast("SafeText", SafeText.literal_template("{n}", counts={"n": count_slot(value)}))
    if isinstance(value, Loc):  # a `str` subclass, so it is checked before any plain `str`
        return loc_text(value)
    if isinstance(value, os.PathLike):
        return cast(
            "SafeText",
            SafeText.literal_template("{where}", paths={"where": path_slot(value)}),
        )
    return record_sink_miss("layout.operand")


def _name(value: object) -> SafeText:
    """A name the user chose, through the one display rule. Only an exact `str` is a name."""
    if type(value) not in (str, operands.Owned):
        return record_sink_miss("layout.operand")
    return name_text(value)


def _declared(value: object) -> SafeText:
    """A name the YAML declared, which may not be text: text goes through the name rule, any
    other value shows only that it is not text, never its content."""
    from decoy_engine.safe_output import SafeText

    if type(value) is str:
        return name_text(value)
    return cast("SafeText", SafeText.const("a value that is not text"))


def run_id_folder(name: str) -> SafeText:
    """`out/<name>/<run-id>`, the folder a project run writes into."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.literal_template("out/{name}/<run-id>", texts={"name": _name(name)})
    )


def claim_file(name: str) -> SafeText:
    """`out/<name>/PIPELINE`, the file that claims a pipeline name."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.literal_template("out/{name}/PIPELINE", texts={"name": _name(name)})
    )


def table_name(name: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.literal_template("the table name {name}", texts={"name": _name(name)})
    )


def flag_nul(flag: Phrase) -> SafeText:
    """`the <flag> path (it has a NUL byte)`."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "the {flag} path (it has a NUL byte)", texts={"flag": _where(flag)}
        ),
    )


def _output_dir_unusable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--out-dir must name an existing directory, or a new directory whose parent exists."
        ),
    )


def _input_missing(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template("{path} does not exist.", texts={"path": _where(path)}),
    )


def _input_wrong_kind(*, path: Place, want_folder: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    if want_folder:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "{path} is a file, but a directory is needed.", texts={"path": _where(path)}
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is a directory, but a file is needed.", texts={"path": _where(path)}
        ),
    )


def _input_unreadable(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template("{path} is not readable.", texts={"path": _where(path)}),
    )


def _project_not_found(*, where: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "No Decoy project found for {where}. Make one with `project new <dir>`, "
            "or pass a pipeline path.",
            texts={"where": _where(where)},
        ),
    )


def _marker_invalid(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is not a valid Decoy project marker: it must be a small YAML file with "
            "`kind: decoy-project/v1`, owned by you and not a link.",
            texts={"path": _where(path)},
        ),
    )


def _marker_untrusted(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The project marker {path} belongs to another user, so it is not trusted. Remove "
            "the file, or make your user its owner.",
            texts={"path": _where(path)},
        ),
    )


def _project_mismatch(*, path: Place, actual: Place, given: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is in the project {actual}, but --project or DECOY_PROJECT names {given}.",
            texts={"path": _where(path), "actual": _where(actual), "given": _where(given)},
        ),
    )


def _pipeline_name_invalid(*, name: object) -> SafeText:
    """The typed `name` is not echoed: a token typed in its place is not a name to repeat."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "That is not a valid pipeline name: use 1 to 64 letters, digits, `_`, `.` or `-`, "
            "start with a letter or digit, do not end with `.`, and avoid Windows device names."
        ),
    )


def _pipeline_name_mismatch(*, path: Place, declared: object, folder: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} declares the name {declared}, but its folder is {folder}. "
            "Change `name:` or rename the folder.",
            texts={"path": _where(path), "declared": _declared(declared), "folder": _name(folder)},
        ),
    )


def _pipeline_name_collision(*, name: str, other: Place, claim: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The pipeline name {name} is already used by {other} (claim {claim}). "
            "Set a different `name:` or rename one YAML, or delete the claim file.",
            texts={"name": _name(name), "other": _where(other), "claim": _where(claim)},
        ),
    )


def _pipeline_file_ambiguous(*, folder: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The pipeline folder {folder} holds both a YAML and a .decoy pipeline file. "
            "Remove one so the pipeline has a single source.",
            texts={"folder": _where(folder)},
        ),
    )


def _output_path_escapes(*, path: Place, base: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The output location {path} is not inside {base}. A relative output path must name a "
            "file under its run folder.",
            texts={"path": _where(path), "base": _where(base)},
        ),
    )


def _path_too_long(*, length: int, limit: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The output path would be {length} characters long as Windows counts them; Windows allows {limit}. "
            "Shorten the project path, the pipeline name or the output path.",
            texts={"length": _where(length), "limit": _where(limit)},
        ),
    )


def _output_path_collision(*, first: Place, second: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Configured outputs {first} and {second} resolve to one destination. "
            "Give each output a different path.",
            texts={"first": _where(first), "second": _where(second)},
        ),
    )


def _output_path_is_source(*, output: Place, source: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The output {output} would replace {source}. Give the output another path.",
            texts={"output": _where(output), "source": _where(source)},
        ),
    )


def _project_root_refused(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} cannot be a project root: it is your home folder, one of its parents, or `/`.",
            texts={"path": _where(path)},
        ),
    )


def _delivery_root_split(*, first: Place, second: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Outputs {first} and {second} are not in one delivery folder. Use relative paths for "
            "all outputs, or put every output directly in one folder.",
            texts={"first": _where(first), "second": _where(second)},
        ),
    )


def _delivery_member_too_deep(*, subject: Place, limit: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Output {subject} is nested more than {limit} folders deep. Use a shorter path.",
            texts={"subject": _where(subject), "limit": _where(limit)},
        ),
    )


def _side_file_in_out(*, flag: Place, base: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{flag} is inside {base}, where Decoy keeps run outputs. Write it outside out/.",
            texts={"flag": _where(flag), "base": _where(base)},
        ),
    )


def _cloud_target_invalid(
    *, table: str, rule: str, field: str | None = None, other: str | None = None
) -> SafeText:
    """`rule` is `key`, `reserved` or `shared`; `field` is the key location, `other` the table
    that already uses the file name."""
    from decoy_engine.safe_output import SafeText

    texts = {
        "table": _name(table),
        "field": _name(field) if field is not None else _none(),
        "other": _name(other) if other is not None else _none(),
    }
    if rule == "key":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "Cloud target table {table} has a {field} that is not a plain object path (no leading "
                "or trailing slash, empty or dot segment, or control character).",
                texts=texts,
            ),
        )
    if rule == "shared":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "Cloud target table {table} shares its file name with table {other}.", texts=texts
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "Cloud target table {table} uses the reserved file name MANIFEST.", texts=texts
        ),
    )


def _cloud_target_unsupported(*, field: str | Phrase, table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Cloud delivery does not support {field} for table {table} in this release.",
            texts={
                "field": field.text() if isinstance(field, Phrase) else _name(field),
                "table": _name(table),
            },
        ),
    )


def _latest_invalid(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The LATEST file in {path} does not name an existing run folder; it is ignored until the next clean run.",
            texts={"path": _where(path)},
        ),
    )


def _latest_link_failed(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Could not make the `current` link in {path}; LATEST still names the last clean run.",
            texts={"path": _where(path)},
        ),
    )


def _latest_write_failed(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Could not write LATEST in {path}; the run itself is unaffected.",
            texts={"path": _where(path)},
        ),
    )


def _latest_commit_uncertain() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "LATEST was replaced, but the folder could not be synced; it may not survive a crash."
        ),
    )


def _folder_commit_uncertain() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "The output folder could not be confirmed on disk; its files may not survive a crash."
        ),
    )


def _gitignore_write_failed(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Could not write {path}; the run goes on without it.",
            texts={"path": _where(path)},
        ),
    )


def _report_not_written() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("The default report was not written; the check's result is unchanged."),
    )


def _project_nested(*, path: Place, outer: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is inside another project ({outer}).",
            texts={"path": _where(path), "outer": _where(outer)},
        ),
    )


def _config_inside_out(*, path: Place) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The pipeline YAML {path} is inside an out/ folder, where run folders live.",
            texts={"path": _where(path)},
        ),
    )


def _report_source_ambiguous() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--source matches no declared source and the config declares several tables; "
            "pass the declared file"
        ),
    )


def _pipeline_unknown(
    *, name: str, root: Place, known: Sequence[str], close: str | None
) -> SafeText:
    """`known` holds the listed pipeline names (none gives the word `none`); `close` the nearest.
    The typed `name` is not echoed; `close` is a real project pipeline name."""
    from decoy_engine.safe_output import SafeText

    listing = joined([_name(n) for n in known]) if known else _none()
    hint = (
        SafeText.literal_template(" Did you mean {close}?", texts={"close": _name(close)})
        if close
        else SafeText.const("")
    )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "No pipeline with that name in {root}. Known pipelines: {known}.{close}",
            texts={"root": _where(root), "known": listing, "close": hint},
        ),
    )


def _none() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("none"))


PROJECT_MARKER_INVALID = Descriptor("layout.project_marker_invalid", typed=_marker_invalid)
PROJECT_MARKER_UNTRUSTED = Descriptor("layout.project_marker_untrusted", typed=_marker_untrusted)
PROJECT_NOT_FOUND = Descriptor("layout.project_not_found", typed=_project_not_found)
PROJECT_MISMATCH = Descriptor("layout.project_mismatch", typed=_project_mismatch)
PIPELINE_UNKNOWN = Descriptor("layout.pipeline_unknown", typed=_pipeline_unknown)
PIPELINE_NAME_INVALID = Descriptor("layout.pipeline_name_invalid", typed=_pipeline_name_invalid)
PIPELINE_NAME_MISMATCH = Descriptor("layout.pipeline_name_mismatch", typed=_pipeline_name_mismatch)
PIPELINE_NAME_COLLISION = Descriptor(
    "layout.pipeline_name_collision", typed=_pipeline_name_collision
)
PIPELINE_FILE_AMBIGUOUS = Descriptor(
    "layout.pipeline_file_ambiguous", typed=_pipeline_file_ambiguous
)
OUTPUT_PATH_ESCAPES = Descriptor("layout.output_path_escapes", typed=_output_path_escapes)
PATH_TOO_LONG = Descriptor("layout.path_too_long", typed=_path_too_long)
OUTPUT_PATH_COLLISION = Descriptor("layout.output_path_collision", typed=_output_path_collision)
OUTPUT_PATH_IS_SOURCE = Descriptor("layout.output_path_is_source", typed=_output_path_is_source)
OUTPUT_DIR_UNUSABLE = Descriptor("layout.output_dir_unusable", typed=_output_dir_unusable)
PROJECT_ROOT_REFUSED = Descriptor("layout.project_root_refused", typed=_project_root_refused)
DELIVERY_ROOT_SPLIT = Descriptor("layout.delivery_root_split", typed=_delivery_root_split)
DELIVERY_MEMBER_TOO_DEEP = Descriptor(
    "layout.delivery_member_too_deep", typed=_delivery_member_too_deep
)
INPUT_MISSING = Descriptor("layout.input_missing", typed=_input_missing)
INPUT_WRONG_KIND = Descriptor("layout.input_wrong_kind", typed=_input_wrong_kind)
INPUT_UNREADABLE = Descriptor("layout.input_unreadable", typed=_input_unreadable)
SIDE_FILE_IN_OUT = Descriptor("layout.side_file_in_out", typed=_side_file_in_out)
CLOUD_TARGET_INVALID = Descriptor("layout.cloud_target_invalid", typed=_cloud_target_invalid)
CLOUD_TARGET_UNSUPPORTED = Descriptor(
    "layout.cloud_target_unsupported", typed=_cloud_target_unsupported
)

LATEST_INVALID = Descriptor("layout.latest_invalid", typed=_latest_invalid)
LATEST_LINK_FAILED = Descriptor("layout.latest_link_failed", typed=_latest_link_failed)
LATEST_WRITE_FAILED = Descriptor("layout.latest_write_failed", typed=_latest_write_failed)
LATEST_COMMIT_UNCERTAIN = Descriptor(
    "layout.publication_commit_uncertain", typed=_latest_commit_uncertain
)
FOLDER_COMMIT_UNCERTAIN = Descriptor(
    "layout.folder_commit_uncertain", typed=_folder_commit_uncertain
)
GITIGNORE_WRITE_FAILED = Descriptor("layout.gitignore_write_failed", typed=_gitignore_write_failed)
REPORT_NOT_WRITTEN = Descriptor("layout.report_not_written", typed=_report_not_written)
PROJECT_NESTED = Descriptor("layout.project_nested", typed=_project_nested)
CONFIG_INSIDE_OUT = Descriptor("layout.config_inside_out", typed=_config_inside_out)
REPORT_SOURCE_AMBIGUOUS = Descriptor("report.source_ambiguous", typed=_report_source_ambiguous)

# `report.*` refusals of the `report` commands. They live here, in the one descriptor module, but
# sit outside the `layout.` namespace because no layout rule produces them.
REPORT_DESCRIPTORS: tuple[Descriptor, ...] = (REPORT_SOURCE_AMBIGUOUS,)

# Codes a gate or command can refuse with (exit 1); the CI rule-code set is derived from them.
GATE_DESCRIPTORS: tuple[Descriptor, ...] = (
    PROJECT_MARKER_INVALID,
    PROJECT_MARKER_UNTRUSTED,
    PROJECT_NOT_FOUND,
    PROJECT_MISMATCH,
    PIPELINE_UNKNOWN,
    PIPELINE_NAME_INVALID,
    PIPELINE_NAME_MISMATCH,
    PIPELINE_NAME_COLLISION,
    PIPELINE_FILE_AMBIGUOUS,
    OUTPUT_PATH_ESCAPES,
    PATH_TOO_LONG,
    OUTPUT_PATH_COLLISION,
    OUTPUT_PATH_IS_SOURCE,
    OUTPUT_DIR_UNUSABLE,
    PROJECT_ROOT_REFUSED,
    DELIVERY_ROOT_SPLIT,
    DELIVERY_MEMBER_TOO_DEEP,
    INPUT_MISSING,
    INPUT_WRONG_KIND,
    INPUT_UNREADABLE,
    SIDE_FILE_IN_OUT,
    CLOUD_TARGET_INVALID,
    CLOUD_TARGET_UNSUPPORTED,
    *REPORT_DESCRIPTORS,
)
WARNING_DESCRIPTORS: tuple[Descriptor, ...] = (
    LATEST_INVALID,
    LATEST_LINK_FAILED,
    LATEST_WRITE_FAILED,
    LATEST_COMMIT_UNCERTAIN,
    FOLDER_COMMIT_UNCERTAIN,
    GITIGNORE_WRITE_FAILED,
    REPORT_NOT_WRITTEN,
    PROJECT_NESTED,
    CONFIG_INSIDE_OUT,
)
GATE_CODES: frozenset[str] = frozenset(d.code for d in GATE_DESCRIPTORS)
WARNING_CODES: frozenset[str] = frozenset(d.code for d in WARNING_DESCRIPTORS)
