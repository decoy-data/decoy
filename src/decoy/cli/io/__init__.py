"""CLI target writers. `cli/_sources.py` (the source reader) moves here under H-1.

The pre-run gate imports `target_format_issues` from here, not from the private module;
`report diff` and the evidence manifest import the read-side format rule the same way.
Saved-scan reading (`load_scan_set`) is exported here too; do not import `_scan_set`.

The project layout services are public here as well: the project root finder, the run-folder
and pipeline-name helpers, and the `layout.*` and `report.*` descriptors. Commands, `cli/project`
and `ci` import them from this package, never from `_project`, `_layout` or `_layout_errors`.

The source and DuckDB helpers `decoy run` uses are re-exported here as one bridge over
`cli/_sources.py` and `cli/_duckdb_source.py`, so `cli/run/` imports no private module.
"""

from typing import TYPE_CHECKING

from decoy.cli._duckdb_source import (
    DuckDBFlag,
    DuckDBSourceError,
    acquire_relation,
    parse_flag,
    parse_flags,
)
from decoy.cli._sources import (
    check_declared_before_acquire,
    duckdb_probe_config,
    duckdb_probe_raw,
    iter_source_chunks,
    names_schema,
    parquet_schema,
    prepared_sources,
    read_source,
    resolve_path,
    resolved_source_config,
    scan_gate_refusals,
    scan_prepared_sources,
    source_schema_and_chunks,
)
from decoy.cli.io._batch import claim_dir as claim_dir
from decoy.cli.io._component import is_portable_component
from decoy.cli.io._delivery import DELIVERABLE_TYPES as DELIVERABLE_TYPES
from decoy.cli.io._delivery import DeliveryHooks as DeliveryHooks
from decoy.cli.io._delivery import DeliverySink as DeliverySink
from decoy.cli.io._delivery import NotDelivered as NotDelivered
from decoy.cli.io._delivery import SideFileBusy as SideFileBusy
from decoy.cli.io._delivery import deliverable as deliverable
from decoy.cli.io._delivery import quiet_hooks as quiet_hooks
from decoy.cli.io._integrity_report import (
    INTEGRITY_OUT_OPTION,
    INTEGRITY_WRITE_FAILED,
    bare_report_config,
    blocked_run,
    config_sha256,
    engine_report,
    load_detector_set,
    post_scan_members,
    pre_scan_models,
    preflight_detectors,
    print_post_scan,
    read_report_config,
    refuse_unchecked_chunked,
    report_detectors,
    report_file,
    run_report,
    write_run_report,
)
from decoy.cli.io._layout import (
    PipelineName,
    RunFolder,
    RunLayout,
    check_path_budget,
    contained_path,
    create_run_folder,
    has_placed_output,
    is_absolute_local,
    is_placed_relative,
    is_uri,
    is_valid_name,
    mint_invocation_id,
    name_dir,
    name_slug,
    new_run_id,
    open_run_layout,
    pipeline_identity,
    pipeline_name_for,
    prepare_out,
    project_relative_posix,
    read_claim,
    relative_outputs,
    shown_path,
    side_file_default,
    side_file_name,
    target_parent_writable,
    write_claim,
)
from decoy.cli.io._layout import declared_file_path as declared_file_path
from decoy.cli.io._layout import (
    quarantine_enabled as quarantine_enabled,
)
from decoy.cli.io._layout_errors import (
    GATE_CODES,
    GATE_DESCRIPTORS,
    OUTPUT_DIR_UNUSABLE,
    OUTPUT_PATH_COLLISION,
    OUTPUT_PATH_ESCAPES,
    PIPELINE_NAME_INVALID,
    PROJECT_NESTED,
    PROJECT_NOT_FOUND,
    PROJECT_ROOT_REFUSED,
    REPORT_DESCRIPTORS,
    REPORT_NOT_WRITTEN,
    REPORT_SOURCE_AMBIGUOUS,
    WARNING_CODES,
    WARNING_DESCRIPTORS,
    Descriptor,
    LayoutError,
    LayoutWarning,
)
from decoy.cli.io._lazy import lazy_sources
from decoy.cli.io._member_file import (
    PIPELINE_FILES,
    PIPELINES_DIR,
    check_member_output,
    member_destination,
    member_file,
    member_has_link,
    other_member_file,
)
from decoy.cli.io._pipelines import (
    PipelineEntry,
    PipelineRef,
    PipelineToken,
    RunHistory,
    explicit_project,
    list_pipelines,
    looks_like_path,
    member_ref,
    out_dir_option,
    parse_pipeline_token,
    pipeline_argument,
    pipeline_label,
    pipeline_option,
    resolve_pipeline,
    run_history,
)
from decoy.cli.io._placement import (
    RESULT_PREFIX,
    Fixed,
    NoLocalOutput,
    OutputPlacement,
    Relative,
    ReportTarget,
    fixed_target_overwrites,
    layout_failures,
    layout_issues,
    open_out_dir,
    owning_pipeline,
    report_dest,
    resolved_output_collisions,
    result_not_replaceable,
)
from decoy.cli.io._placement import DeliveryRoot as DeliveryRoot
from decoy.cli.io._placement import Split as Split
from decoy.cli.io._placement import delivery_root as delivery_root
from decoy.cli.io._pointer import read_latest as read_latest
from decoy.cli.io._project import (
    DECOY_DIR,
    DECOY_DIR_GITIGNORE,
    OwnedYaml,
    OwnedYamlError,
    Project,
    ensure_decoy_dir,
    find_project,
    read_owned_yaml,
    write_decoy_gitignore,
    write_project_marker,
)
from decoy.cli.io._published import Ledger as Ledger
from decoy.cli.io._published import PublishedOutput as PublishedOutput
from decoy.cli.io._run_id import is_run_id
from decoy.cli.io._run_outputs import OutputKind, RunOutput, replaces_final, run_outputs
from decoy.cli.io._scan_set import (
    ScanSetFormatError,
    load_scan_set,
    scan_set_from_data,
    select_table,
)
from decoy.cli.io._scratch_leftovers import doctor_row as scratch_doctor_row
from decoy.cli.io._scratch_leftovers import leftover_scratch as leftover_scratch
from decoy.cli.io._scratch_leftovers import run_start_line as scratch_run_line
from decoy.cli.io._side_lock import SideFile as SideFile
from decoy.cli.io._small_file import UnsafeFileError, read_small_file
from decoy.cli.io._source_facts import pipeline_source_facts
from decoy.cli.io._targets import (
    STREAMING_UNSUPPORTED,
    TARGET_SUFFIX,
    TargetFormatError,
    check_csv_types,
    check_output_path,
    check_target_formats,
    declared_format,
    entry_format,
    format_for_path,
    input_format,
    is_target_format,
    resolve_target_format,
    sample_target_format,
    table_records,
    target_format_issues,
    write_chunked_output,
    write_private_table,
    write_table,
    write_targets,
)
from decoy.cli.io.delivery import TargetSink as TargetSink
from decoy.cli.io.resident import (
    TARGET_TABLE_MISSING as TARGET_TABLE_MISSING,
)
from decoy.cli.io.resident import (
    TargetTableMissingError as TargetTableMissingError,
)
from decoy.cli.io.resident import (
    file_targets as file_targets,
)
from decoy.cli.io.resident import (
    refuse_missing_targets as refuse_missing_targets,
)

if TYPE_CHECKING:
    from decoy_engine import PreparedDeclaredSources as PreparedDeclaredSources

# `quarantine_enabled` is re-exported by alias and kept out of `__all__`: the engine has a
# reason code spelled the same, and the reason-code copy sentry reads any such string constant
# as a copy.
__all__ = [
    "DECOY_DIR",
    "DECOY_DIR_GITIGNORE",
    "DELIVERABLE_TYPES",
    "GATE_CODES",
    "GATE_DESCRIPTORS",
    "INTEGRITY_OUT_OPTION",
    "INTEGRITY_WRITE_FAILED",
    "OUTPUT_DIR_UNUSABLE",
    "OUTPUT_PATH_COLLISION",
    "OUTPUT_PATH_ESCAPES",
    "PIPELINES_DIR",
    "PIPELINE_FILES",
    "PIPELINE_NAME_INVALID",
    "PROJECT_NESTED",
    "PROJECT_NOT_FOUND",
    "PROJECT_ROOT_REFUSED",
    "REPORT_DESCRIPTORS",
    "REPORT_NOT_WRITTEN",
    "REPORT_SOURCE_AMBIGUOUS",
    "RESULT_PREFIX",
    "STREAMING_UNSUPPORTED",
    "TARGET_SUFFIX",
    "WARNING_CODES",
    "WARNING_DESCRIPTORS",
    "DeliveryHooks",
    "DeliveryRoot",
    "DeliverySink",
    "Descriptor",
    "DuckDBFlag",
    "DuckDBSourceError",
    "Fixed",
    "LayoutError",
    "LayoutWarning",
    "Ledger",
    "NoLocalOutput",
    "NotDelivered",
    "OutputKind",
    "OutputPlacement",
    "OwnedYaml",
    "OwnedYamlError",
    "PipelineEntry",
    "PipelineName",
    "PipelineRef",
    "PipelineToken",
    "Project",
    "PublishedOutput",
    "Relative",
    "ReportTarget",
    "RunFolder",
    "RunHistory",
    "RunLayout",
    "RunOutput",
    "ScanSetFormatError",
    "SideFile",
    "SideFileBusy",
    "Split",
    "TargetFormatError",
    "TargetSink",
    "UnsafeFileError",
    "acquire_relation",
    "bare_report_config",
    "blocked_run",
    "check_csv_types",
    "check_declared_before_acquire",
    "check_member_output",
    "check_output_path",
    "check_path_budget",
    "check_target_formats",
    "config_sha256",
    "contained_path",
    "create_run_folder",
    "declared_format",
    "deliverable",
    "delivery_root",
    "duckdb_probe_config",
    "duckdb_probe_raw",
    "engine_report",
    "ensure_decoy_dir",
    "entry_format",
    "explicit_project",
    "find_project",
    "fixed_target_overwrites",
    "format_for_path",
    "has_placed_output",
    "input_format",
    "is_absolute_local",
    "is_placed_relative",
    "is_portable_component",
    "is_run_id",
    "is_target_format",
    "is_uri",
    "is_valid_name",
    "iter_source_chunks",
    "layout_failures",
    "layout_issues",
    "lazy_sources",
    "leftover_scratch",
    "list_pipelines",
    "load_detector_set",
    "load_scan_set",
    "looks_like_path",
    "member_destination",
    "member_file",
    "member_has_link",
    "member_ref",
    "mint_invocation_id",
    "name_dir",
    "name_slug",
    "names_schema",
    "new_run_id",
    "open_out_dir",
    "open_run_layout",
    "other_member_file",
    "out_dir_option",
    "owning_pipeline",
    "parquet_schema",
    "parse_flag",
    "parse_flags",
    "parse_pipeline_token",
    "pipeline_argument",
    "pipeline_identity",
    "pipeline_label",
    "pipeline_name_for",
    "pipeline_option",
    "pipeline_source_facts",
    "post_scan_members",
    "pre_scan_models",
    "preflight_detectors",
    "prepare_out",
    "prepared_sources",
    "print_post_scan",
    "project_relative_posix",
    "quiet_hooks",
    "read_claim",
    "read_owned_yaml",
    "read_report_config",
    "read_small_file",
    "read_source",
    "refuse_unchecked_chunked",
    "relative_outputs",
    "replaces_final",
    "report_dest",
    "report_detectors",
    "report_file",
    "resolve_path",
    "resolve_pipeline",
    "resolve_target_format",
    "resolved_output_collisions",
    "resolved_source_config",
    "result_not_replaceable",
    "run_history",
    "run_outputs",
    "run_report",
    "sample_target_format",
    "scan_gate_refusals",
    "scan_prepared_sources",
    "scan_set_from_data",
    "scratch_doctor_row",
    "scratch_run_line",
    "select_table",
    "shown_path",
    "side_file_default",
    "side_file_name",
    "source_schema_and_chunks",
    "table_records",
    "target_format_issues",
    "target_parent_writable",
    "write_chunked_output",
    "write_claim",
    "write_decoy_gitignore",
    "write_private_table",
    "write_project_marker",
    "write_run_report",
    "write_table",
    "write_targets",
]
