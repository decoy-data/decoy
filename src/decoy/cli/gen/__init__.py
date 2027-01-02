"""Generation helpers for the CLI: the shared fit, the `run --rows` preview, the CSV scaffold and the `explain generation` text.

Commands import from this package, never from its `_` modules.
"""

from decoy.cli.gen._fit import (
    FIT_SAMPLE_SEED,
    ExactFit,
    FitSourceError,
    csv_changed_text,
    fit_exact_snapshot,
    parse_joint_pairs,
    read_fit_csv,
    unreadable_error,
    unreadable_text,
)
from decoy.cli.gen._preview import (
    RAISE_ROWS_HINT,
    ROWS_MAX,
    ROWS_MIN,
    refusal,
    render_preview,
    sample_tables,
    scale_row_counts,
)
from decoy.cli.gen._scaffold import position_labels, scaffold_generate, shown_names
from decoy.cli.gen._topic import (
    RATIONALE_DECLARED,
    common_options,
    generation_body,
    generation_info,
    shown_generation,
    type_entries,
)

__all__ = [
    "FIT_SAMPLE_SEED",
    "RAISE_ROWS_HINT",
    "RATIONALE_DECLARED",
    "ROWS_MAX",
    "ROWS_MIN",
    "ExactFit",
    "FitSourceError",
    "common_options",
    "csv_changed_text",
    "fit_exact_snapshot",
    "generation_body",
    "generation_info",
    "parse_joint_pairs",
    "position_labels",
    "read_fit_csv",
    "refusal",
    "render_preview",
    "sample_tables",
    "scaffold_generate",
    "scale_row_counts",
    "shown_generation",
    "shown_names",
    "type_entries",
    "unreadable_error",
    "unreadable_text",
]
