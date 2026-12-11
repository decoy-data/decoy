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
from typing import TYPE_CHECKING, cast

from decoy._display import Loc
from decoy._safe_messages import joined, loc_text, name_text, store_text
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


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


@dataclass(frozen=True)
class Descriptor:
    """One code with its fixed message, written once as typed text.

    `typed` builds the sentence from a literal inside a function; `{field}` slots take paths,
    names, locations or counts. The `str` view for warnings and other callers comes from it.
    """

    code: str
    typed: Callable[..., SafeText]

    def message(self, **fields: object) -> str:
        return str(self.typed(**fields))

    def warning(self, **fields: object) -> LayoutWarning:
        return LayoutWarning(self.code, self.message(**fields))

    def error(self, **fields: object) -> LayoutError:
        text = self.typed(**fields)
        error = LayoutError(self.code, str(text))
        store_text(error, text)
        return error


def _where(value: object) -> SafeText:
    """A place or number named in a sentence: a count, a location, or a path or fixed phrase
    through the path rule (a spelling it refuses shows `<withheld>`)."""
    from decoy_engine.safe_output import SafeText

    if type(value) is SafeText:  # fixed prose built by `layout_phrase`
        return value
    if isinstance(value, int):
        return cast("SafeText", SafeText.literal_template("{n}", counts={"n": count_slot(value)}))
    if isinstance(value, Loc):
        return loc_text(value)
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{where}",
            paths={"where": path_slot(value if isinstance(value, os.PathLike) else str(value))},
        ),
    )


def layout_phrase(kind: str, value: str | None = None) -> SafeText:
    """Fixed prose that a layout refusal names in place of a path, written as a literal here so
    no sentence goes through the path rule. `value` is the one variable part, in its own slot."""
    from decoy_engine.safe_output import SafeText

    if kind == "run_id_folder":
        return cast(
            "SafeText",
            SafeText.literal_template("out/{name}/<run-id>", texts={"name": _name(value)}),
        )
    if kind == "flag_nul":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "the {name} path (it has a NUL byte)", texts={"name": _where(value)}
            ),
        )
    if kind == "table_name":
        return cast(
            "SafeText",
            SafeText.literal_template("the table name {name}", texts={"name": _name(value)}),
        )
    fixed = {
        "project_out": SafeText.const("the project's out/ folder"),
        "url": SafeText.const("a URL"),
        "empty": SafeText.const("an empty path"),
        "nul_path": SafeText.const("a path with a NUL byte"),
        "previous_result": SafeText.const("a file that is not a previous run result"),
        "pipeline_folder": SafeText.const("the pipeline's folder"),
    }
    return cast("SafeText", fixed[kind])


def _name(value: object) -> SafeText:
    """A name the user chose, through the one display rule."""
    return name_text(str(value))


def _output_dir_unusable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--out-dir must name an existing directory, or a new directory whose parent exists."
        ),
    )


def _project_not_found(*, where: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "No Decoy project found for {where}. Make one with `project new <dir>`, "
            "or pass a pipeline path.",
            texts={"where": _where(where)},
        ),
    )


def _marker_invalid(*, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is not a valid Decoy project marker: it must be a small YAML file with "
            "`kind: decoy-project/v1`, owned by you and not a link.",
            texts={"path": _where(path)},
        ),
    )


def _marker_untrusted(*, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The project marker {path} belongs to another user, so it is not trusted. Remove "
            "the file, or make your user its owner.",
            texts={"path": _where(path)},
        ),
    )


def _project_mismatch(*, path: object, actual: object, given: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is in the project {actual}, but --project or DECOY_PROJECT names {given}.",
            texts={"path": _where(path), "actual": _where(actual), "given": _where(given)},
        ),
    )


def _pipeline_name_invalid(*, name: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{name} is not a valid pipeline name: use 1 to 64 letters, digits, `_`, `.` or `-`, "
            "start with a letter or digit, do not end with `.`, and avoid Windows device names.",
            texts={"name": _name(name)},
        ),
    )


def _pipeline_name_mismatch(*, path: object, declared: object, folder: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} declares the name {declared}, but its folder is {folder}. "
            "Change `name:` or rename the folder.",
            texts={"path": _where(path), "declared": _name(declared), "folder": _where(folder)},
        ),
    )


def _pipeline_name_collision(*, name: object, other: object, claim: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The pipeline name {name} is already used by {other} (claim {claim}). "
            "Set a different `name:` or rename one YAML, or delete the claim file.",
            texts={"name": _name(name), "other": _where(other), "claim": _where(claim)},
        ),
    )


def _pipeline_file_ambiguous(*, folder: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The pipeline folder {folder} holds both a YAML and a .decoy pipeline file. "
            "Remove one so the pipeline has a single source.",
            texts={"folder": _where(folder)},
        ),
    )


def _output_path_escapes(*, path: object, base: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The output location {path} is not inside {base}. A relative output path must name a "
            "file under its run folder.",
            texts={"path": _where(path), "base": _where(base)},
        ),
    )


def _path_too_long(*, length: object, limit: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The output path would be {length} characters long as Windows counts them; Windows allows {limit}. "
            "Shorten the project path, the pipeline name or the output path.",
            texts={"length": _where(length), "limit": _where(limit)},
        ),
    )


def _output_path_collision(*, first: object, second: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Configured outputs {first} and {second} resolve to one destination. "
            "Give each output a different path.",
            texts={"first": _where(first), "second": _where(second)},
        ),
    )


def _project_root_refused(*, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} cannot be a project root: it is your home folder, one of its parents, or `/`.",
            texts={"path": _where(path)},
        ),
    )


def _delivery_root_split(*, first: object, second: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Outputs {first} and {second} are not in one delivery folder. Use relative paths for "
            "all outputs, or put every output directly in one folder.",
            texts={"first": _where(first), "second": _where(second)},
        ),
    )


def _delivery_member_too_deep(*, subject: object, limit: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Output {subject} is nested more than {limit} folders deep. Use a shorter path.",
            texts={"subject": _where(subject), "limit": _where(limit)},
        ),
    )


def _side_file_in_out(*, flag: object, base: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{flag} is inside {base}, where Decoy keeps run outputs. Write it outside out/.",
            texts={"flag": _where(flag), "base": _where(base)},
        ),
    )


def _cloud_target_invalid(
    *, subject: object, rule: str, field: object = None, other: object = None
) -> SafeText:
    """`rule` is `key`, `reserved` or `shared`; `field` and `other` fill the first and last."""
    from decoy_engine.safe_output import SafeText

    texts = {"subject": _where(subject), "field": _where(field), "other": _where(other)}
    if rule == "key":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "Cloud target {subject} has a {field} that is not a plain object path (no leading "
                "or trailing slash, empty or dot segment, or control character).",
                texts=texts,
            ),
        )
    if rule == "shared":
        return cast(
            "SafeText",
            SafeText.literal_template(
                "Cloud target {subject} shares its file name with table {other}.", texts=texts
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "Cloud target {subject} uses the reserved file name MANIFEST.", texts=texts
        ),
    )


def _cloud_target_unsupported(*, field: object, subject: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Cloud delivery does not support {field} for {subject} in this release.",
            texts={"field": _where(field), "subject": _where(subject)},
        ),
    )


def _latest_invalid(*, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "The LATEST file in {path} does not name an existing run folder; it is ignored until the next clean run.",
            texts={"path": _where(path)},
        ),
    )


def _latest_link_failed(*, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "Could not make the `current` link in {path}; LATEST still names the last clean run.",
            texts={"path": _where(path)},
        ),
    )


def _latest_write_failed(*, path: object) -> SafeText:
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
            "The files were replaced, but the folder could not be synced; they may not survive a crash."
        ),
    )


def _gitignore_write_failed(*, path: object) -> SafeText:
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


def _project_nested(*, path: object, outer: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{path} is inside another project ({outer}).",
            texts={"path": _where(path), "outer": _where(outer)},
        ),
    )


def _config_inside_out(*, path: object) -> SafeText:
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
    *, name: object, root: object, known: Sequence[str], close: str | None
) -> SafeText:
    """`known` holds the listed pipeline names (none gives the word `none`); `close` the nearest."""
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
            "No pipeline named {name} in {root}. Known pipelines: {known}.{close}",
            texts={"name": _name(name), "root": _where(root), "known": listing, "close": hint},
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
OUTPUT_DIR_UNUSABLE = Descriptor("layout.output_dir_unusable", typed=_output_dir_unusable)
PROJECT_ROOT_REFUSED = Descriptor("layout.project_root_refused", typed=_project_root_refused)
DELIVERY_ROOT_SPLIT = Descriptor("layout.delivery_root_split", typed=_delivery_root_split)
DELIVERY_MEMBER_TOO_DEEP = Descriptor(
    "layout.delivery_member_too_deep", typed=_delivery_member_too_deep
)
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
    OUTPUT_DIR_UNUSABLE,
    PROJECT_ROOT_REFUSED,
    DELIVERY_ROOT_SPLIT,
    DELIVERY_MEMBER_TOO_DEEP,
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
