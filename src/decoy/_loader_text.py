"""The loader codes whose problem text may be shown as it is. Stdlib only."""

from __future__ import annotations

# The loader codes whose message is built only from checked slots, so a config problem with one of
# these codes may show its own text. Every other code gets the catalog summary
# (`gate.problem_text`). `lang.config` is not here: it once embedded the engine's prose.
# - `yaml.*`: fixed sentences that name no byte, line or value of the file.
# - `config.variable_token`: a fixed sentence plus a checked location.
# - `lang.*`: each diagnostic is built by `lang._errors.diagnostic`, whose token slots go through
#   the display rule and whose other slots hold fixed words or a count.
# `tests/unit/test_loader_text_codes.py` holds one case per code and fails when this set and the
# language's code table drift apart.
CHECKED_TEXT_CODES: frozenset[str] = frozenset(
    {
        "yaml.not_utf8",
        "yaml.parse_error",
        "yaml.empty",
        "yaml.not_mapping",
        "config.variable_token",
        "lang.block_arguments",
        "lang.block_repeated",
        "lang.column_repeated",
        "lang.connector_arguments",
        "lang.connector_option_required",
        "lang.convert",
        "lang.empty",
        "lang.expect_argument",
        "lang.expression",
        "lang.format",
        "lang.format_unknown",
        "lang.generator_argument",
        "lang.generator_arguments",
        "lang.generator_in_masked_table",
        "lang.group_too_small",
        "lang.let_modified",
        "lang.let_repeated",
        "lang.let_shadows_strategy",
        "lang.link_arity",
        "lang.link_needs_namespace",
        "lang.link_unknown_column",
        "lang.link_unknown_table",
        "lang.name_empty",
        "lang.nesting",
        "lang.not_convertible",
        "lang.number",
        "lang.option_not_allowed",
        "lang.option_repeated",
        "lang.orphans_missing",
        "lang.positional_after_option",
        "lang.reference_not_allowed",
        "lang.sample_rows",
        "lang.seed_missing",
        "lang.setting_repeated",
        "lang.shape_not_read",
        "lang.shape_unknown",
        "lang.shape_wrong_family",
        "lang.strategy_arguments",
        "lang.string_escape",
        "lang.subset_condition",
        "lang.syntax",
        "lang.table_repeated",
        "lang.unknown_connector",
        "lang.unknown_generator",
        "lang.unknown_strategy",
        "lang.unprintable_name",
        "lang.unprintable_number",
        "lang.unreviewed",
        "lang.version",
    }
)
