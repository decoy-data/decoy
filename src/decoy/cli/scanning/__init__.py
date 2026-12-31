"""`decoy scan` internals: argument resolution, the engine call, the report and the diff rules.

Other packages import these names, never `decoy.cli.scanning._multi`, `._engine_call` or `._diff`.
"""

from decoy.cli.scanning._detectors import (
    DETECTORS_OPTION,
    NER_MODEL_OPTION,
    DetectorsUsageError,
    detector_members,
    detectors_line,
    preflight,
    resolve_pre_scan,
)
from decoy.cli.scanning._diff import ScanDiff, diff_scan_sets, pii_bucket
from decoy.cli.scanning._engine_call import (
    DEFAULT_SCAN_ROWS,
    SampleStrategy,
    ScanRun,
    ScanUsageError,
    check_scan_options,
    core_bytes,
    scan_descriptors,
)
from decoy.cli.scanning._failure import scan_failure
from decoy.cli.scanning._header import header_option, require_header_row, scan_first_row
from decoy.cli.scanning._help import (
    DIFF_EPILOG,
    FIELDS_EPILOG,
    NEXT_CHANGED,
    NEXT_FIELDS,
    NEXT_SHOW,
    SCAN_EPILOG,
    SHOW_EPILOG,
)
from decoy.cli.scanning._multi import (
    API_SPELLING,
    CLI_SPELLING,
    ScanSpelling,
    is_fixed_width_path,
    resolve_sources,
    run_scan,
    saved_field_facts,
    table_name_from_path,
)
from decoy.cli.scanning._save import (
    LIBRARY_OPTION,
    OUTPUT_DETAIL_OPTION,
    SAVE_OPTION,
    ScanSaveRequest,
    check_savable,
)
from decoy.cli.scanning._saved import DIFF_LIBRARY_OPTION, LATEST_OPTION, resolve_pair
from decoy.cli.scanning._scan_text import dataframe_options
from decoy.cli.scanning._separator import separator_in, warn_separators

__all__ = [
    "API_SPELLING",
    "CLI_SPELLING",
    "DEFAULT_SCAN_ROWS",
    "DETECTORS_OPTION",
    "DIFF_EPILOG",
    "DIFF_LIBRARY_OPTION",
    "FIELDS_EPILOG",
    "LATEST_OPTION",
    "LIBRARY_OPTION",
    "NER_MODEL_OPTION",
    "NEXT_CHANGED",
    "NEXT_FIELDS",
    "NEXT_SHOW",
    "OUTPUT_DETAIL_OPTION",
    "SAVE_OPTION",
    "SCAN_EPILOG",
    "SHOW_EPILOG",
    "DetectorsUsageError",
    "SampleStrategy",
    "ScanDiff",
    "ScanRun",
    "ScanSaveRequest",
    "ScanSpelling",
    "ScanUsageError",
    "check_savable",
    "check_scan_options",
    "core_bytes",
    "dataframe_options",
    "detector_members",
    "detectors_line",
    "diff_scan_sets",
    "header_option",
    "is_fixed_width_path",
    "pii_bucket",
    "preflight",
    "require_header_row",
    "resolve_pair",
    "resolve_pre_scan",
    "resolve_sources",
    "run_scan",
    "saved_field_facts",
    "scan_descriptors",
    "scan_failure",
    "scan_first_row",
    "separator_in",
    "table_name_from_path",
    "warn_separators",
]
