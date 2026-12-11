"""The `layout.*` and `report.*` descriptors: one registry of codes and fixed, value-free messages.

Every refusal and warning of the project layout (project root, pipeline names, run folders)
is built from a `Descriptor` here. A message template names folders, files, pipeline names
and counts, never a row value, and no other module writes a `layout.*` code as a literal
(`tests/sentry/io_policy/test_layout_errors.py`). Gate findings, command errors and the CI
rule-code set all read this registry through the public `decoy.cli.io` package.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import store_text, token_text
from decoy._safe_slots import path_slot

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
    """One code with its fixed message template; `{field}` slots take paths, names or counts."""

    code: str
    template: str = ""
    # A descriptor that run-path refusals show as typed text writes its sentence once, here, as
    # typed text; its `str` form is derived from it. Without one, `template` is the sentence.
    typed: Callable[..., SafeText] | None = None

    def message(self, **fields: object) -> str:
        if self.typed is not None:
            return str(self.typed(**fields))
        return self.template.format(**fields)

    def warning(self, **fields: object) -> LayoutWarning:
        return LayoutWarning(self.code, self.message(**fields))

    def error(self, **fields: object) -> LayoutError:
        if self.typed is None:
            return LayoutError(self.code, self.message(**fields))
        text = self.typed(**fields)
        error = LayoutError(self.code, str(text))
        store_text(error, text)
        return error


def _where(value: object) -> SafeText:
    """A place named in a sentence: a path as a path slot, a fixed phrase as a name."""
    from decoy_engine.safe_output import SafeText

    if isinstance(value, os.PathLike):
        return cast(
            "SafeText", SafeText.literal_template("{where}", paths={"where": path_slot(value)})
        )
    return token_text(str(value))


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


PROJECT_MARKER_INVALID = Descriptor("layout.project_marker_invalid", typed=_marker_invalid)
PROJECT_MARKER_UNTRUSTED = Descriptor("layout.project_marker_untrusted", typed=_marker_untrusted)
PROJECT_NOT_FOUND = Descriptor("layout.project_not_found", typed=_project_not_found)
PROJECT_MISMATCH = Descriptor(
    "layout.project_mismatch",
    "{path} is in the project {actual}, but --project or DECOY_PROJECT names {given}.",
)
PIPELINE_UNKNOWN = Descriptor(
    "layout.pipeline_unknown",
    "No pipeline named {name} in {root}. Known pipelines: {known}.{close}",
)
PIPELINE_NAME_INVALID = Descriptor(
    "layout.pipeline_name_invalid",
    "{name} is not a valid pipeline name: use 1 to 64 letters, digits, `_`, `.` or `-`, "
    "start with a letter or digit, do not end with `.`, and avoid Windows device names.",
)
PIPELINE_NAME_MISMATCH = Descriptor(
    "layout.pipeline_name_mismatch",
    "{path} declares the name {declared}, but its folder is {folder}. "
    "Change `name:` or rename the folder.",
)
PIPELINE_NAME_COLLISION = Descriptor(
    "layout.pipeline_name_collision",
    "The pipeline name {name} is already used by {other} (claim {claim}). "
    "Set a different `name:` or rename one YAML, or delete the claim file.",
)
PIPELINE_FILE_AMBIGUOUS = Descriptor(
    "layout.pipeline_file_ambiguous",
    "The pipeline folder {folder} holds both a YAML and a .decoy pipeline file. "
    "Remove one so the pipeline has a single source.",
)
OUTPUT_PATH_ESCAPES = Descriptor(
    "layout.output_path_escapes",
    "The output location {path} is not inside {base}. A relative output path must name a "
    "file under its run folder.",
)
PATH_TOO_LONG = Descriptor(
    "layout.path_too_long",
    "The output path would be {length} characters long as Windows counts them; Windows allows {limit}. "
    "Shorten the project path, the pipeline name or the output path.",
)
OUTPUT_PATH_COLLISION = Descriptor(
    "layout.output_path_collision",
    "Configured outputs {first} and {second} resolve to one destination. "
    "Give each output a different path.",
)
OUTPUT_DIR_UNUSABLE = Descriptor("layout.output_dir_unusable", typed=_output_dir_unusable)
PROJECT_ROOT_REFUSED = Descriptor(
    "layout.project_root_refused",
    "{path} cannot be a project root: it is your home folder, one of its parents, or `/`.",
)
DELIVERY_ROOT_SPLIT = Descriptor(
    "layout.delivery_root_split",
    "Outputs {first} and {second} are not in one delivery folder. Use relative paths for "
    "all outputs, or put every output directly in one folder.",
)
DELIVERY_MEMBER_TOO_DEEP = Descriptor(
    "layout.delivery_member_too_deep",
    "Output {subject} is nested more than {limit} folders deep. Use a shorter path.",
)
SIDE_FILE_IN_OUT = Descriptor(
    "layout.side_file_in_out",
    "{flag} is inside {base}, where Decoy keeps run outputs. Write it outside out/.",
)
CLOUD_TARGET_INVALID = Descriptor(
    "layout.cloud_target_invalid",
    "Cloud target {subject} {rule}.",
)
CLOUD_TARGET_UNSUPPORTED = Descriptor(
    "layout.cloud_target_unsupported",
    "Cloud delivery does not support {field} for {subject} in this release.",
)

LATEST_INVALID = Descriptor(
    "layout.latest_invalid",
    "The LATEST file in {path} does not name an existing run folder; it is ignored until the next clean run.",
)
LATEST_LINK_FAILED = Descriptor(
    "layout.latest_link_failed",
    "Could not make the `current` link in {path}; LATEST still names the last clean run.",
)
LATEST_WRITE_FAILED = Descriptor(
    "layout.latest_write_failed",
    "Could not write LATEST in {path}; the run itself is unaffected.",
)
LATEST_COMMIT_UNCERTAIN = Descriptor(
    "layout.publication_commit_uncertain",
    "LATEST was replaced, but the folder could not be synced; it may not survive a crash.",
)
FOLDER_COMMIT_UNCERTAIN = Descriptor(
    "layout.folder_commit_uncertain",
    "The files were replaced, but the folder could not be synced; they may not survive a crash.",
)
GITIGNORE_WRITE_FAILED = Descriptor(
    "layout.gitignore_write_failed",
    "Could not write {path}; the run goes on without it.",
)
REPORT_NOT_WRITTEN = Descriptor(
    "layout.report_not_written",
    "The default report was not written; the check's result is unchanged.",
)
PROJECT_NESTED = Descriptor(
    "layout.project_nested",
    "{path} is inside another project ({outer}).",
)
CONFIG_INSIDE_OUT = Descriptor(
    "layout.config_inside_out",
    "The pipeline YAML {path} is inside an out/ folder, where run folders live.",
)
REPORT_SOURCE_AMBIGUOUS = Descriptor(
    "report.source_ambiguous",
    "--source matches no declared source and the config declares several tables; "
    "pass the declared file",
)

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
