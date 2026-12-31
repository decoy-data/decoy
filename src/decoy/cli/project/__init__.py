"""`decoy project`: make, show and list projects (a folder with a `decoy.yaml` marker).

`decoy init` takes its placement and scaffold text from the names exported here, never from a
`_` module. Commands import the project layout services from the public `decoy.cli.io` package, never a
`_` module there. `project_app` is registered in `decoy.__main__`.
"""

from __future__ import annotations

import typer

from decoy.cli.project import _init_text as init_text
from decoy.cli.project._columns import (
    yaml_quote,
)
from decoy.cli.project._common import print_warnings, warning_records
from decoy.cli.project._init_errors import (
    OUTPUT_EXISTS,
    PresetTemplateError,
    ScaffoldError,
    UnsupportedSourceError,
)
from decoy.cli.project._init_writes import (
    confirm_overwrites,
    guard_init_outputs,
    protected_inputs,
    publish_init_files,
)
from decoy.cli.project._list import LIST_EPILOG, list_command
from decoy.cli.project._new import NEW_EPILOG, create_project, new_command
from decoy.cli.project._preset import (
    columns_from_file,
    extra_sources,
    own_decoy,
    own_yaml,
    source_descriptor,
)
from decoy.cli.project._run_all import only_pipeline, run_all
from decoy.cli.project._scaffold import (
    SOURCE_SUFFIXES,
    Placement,
    ScaffoldKind,
    check_header_flag,
    placed_members,
    prepare,
    resolve_destination,
    scaffold_kind,
    source_text,
    target_text,
)
from decoy.cli.project._scan_scaffold import (
    Scaffold,
    ScanOptions,
    build_scaffold,
    check_destination,
    check_token_count,
    classify_tokens,
    file_to_fit,
    refuse,
    refuse_unusable_names,
    refuse_unusable_sources,
    report_scaffold,
)
from decoy.cli.project._show import SHOW_EPILOG, show_command

project_app = typer.Typer(
    name="project",
    help="Make and inspect projects: one folder per client, holding pipelines, outputs and records.",
    no_args_is_help=True,
    add_completion=False,
)
project_app.command(name="new", epilog=NEW_EPILOG)(new_command)
project_app.command(name="show", epilog=SHOW_EPILOG)(show_command)
project_app.command(name="list", epilog=LIST_EPILOG)(list_command)

__all__ = [
    "OUTPUT_EXISTS",
    "SOURCE_SUFFIXES",
    "Placement",
    "PresetTemplateError",
    "Scaffold",
    "ScaffoldError",
    "ScaffoldKind",
    "ScanOptions",
    "UnsupportedSourceError",
    "build_scaffold",
    "check_destination",
    "check_header_flag",
    "check_token_count",
    "classify_tokens",
    "columns_from_file",
    "confirm_overwrites",
    "create_project",
    "extra_sources",
    "file_to_fit",
    "guard_init_outputs",
    "init_text",
    "only_pipeline",
    "own_decoy",
    "own_yaml",
    "placed_members",
    "prepare",
    "print_warnings",
    "project_app",
    "protected_inputs",
    "publish_init_files",
    "refuse",
    "refuse_unusable_names",
    "refuse_unusable_sources",
    "report_scaffold",
    "resolve_destination",
    "run_all",
    "scaffold_kind",
    "source_descriptor",
    "source_text",
    "target_text",
    "warning_records",
    "yaml_quote",
]
