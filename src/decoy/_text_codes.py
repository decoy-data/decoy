"""The language's code table, the codes whose problem text may be shown as written, and what a
notification says when Decoy itself did not deliver it.

A neutral module that imports nothing when it loads, below both `decoy.lang` (which owns each message) and the
CLI's `gate.problem_text` (which must not load the compiler for a YAML file). `lang/_codes.py`
reads `CODES` from here; the table is the one place a `lang.*` code is spelled.

A config problem with a code in `checked_text_codes()` carries a message built only from checked
slots, so it may be printed. Every other code gets the catalog summary.

- `yaml.*`: fixed sentences that name no byte, line or value of the file.
- `config.variable_token`, `config.table_name_refused`: a fixed sentence plus a checked location.
- `lang.*`: every code in `CODES` except `ENGINE_PROSE_CODE` (`lang.config`), which once carried
  the engine's prose. Each diagnostic is built by `lang._errors.diagnostic`, whose token slots go
  through the display rule and whose other slots hold fixed words or a count.

`tests/unit/test_loader_text_codes.py` holds one case per code and fails when this set drifts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from decoy_engine.safe_output import SafeText

ENGINE_PROSE_CODE = "lang.config"

CODES: dict[str, str] = {
    "lang.block_arguments": "A statement was given more plain values than it takes",
    "lang.block_repeated": "A statement that may appear once appears twice",
    "lang.column_repeated": "A column has two rules, or two links",
    "lang.config": "The engine refused the compiled pipeline; its own code is in `engine_code`",
    "lang.connector_arguments": "A source or target was given the wrong number of plain values",
    "lang.connector_option_required": "A `csv` source does not say `header: true` or `header: false`; the language has no default",
    "lang.convert": "A YAML pipeline cannot be written as a `.decoy` program; the message names the block or gives the compiler's reason",
    "lang.empty": "The pipeline file has no text",
    "lang.expect_argument": "A check was given a plain value",
    "lang.expression": "An expression cannot be held by the language",
    "lang.format": "Formatting would have changed the program; the file is left alone",
    "lang.format_unknown": "The format of an `s3` or `gcs` object cannot be told from its name",
    "lang.generator_argument": "A generator was given a computed value, or written without its call",
    "lang.generator_arguments": "A generator was given more plain values than it takes",
    "lang.generator_in_masked_table": "A masked table defines a column with a generator",
    "lang.group_too_small": "`{...}` has one column",
    "lang.keep_not_in_group": "`keep` names a column that is not in the group or cannot be kept",
    "lang.let_modified": "A `let` name was given options or words",
    "lang.let_repeated": "A `let` name is defined twice",
    "lang.let_shadows_strategy": "A `let` has a strategy's name",
    "lang.link_arity": "The child and parent keys have different numbers of columns",
    "lang.link_needs_namespace": "The parent key has no namespace",
    "lang.link_unknown_column": "The parent table has no rule for that key",
    "lang.link_unknown_table": "The parent table is not in the pipeline",
    "lang.name_empty": "A quoted name is empty",
    "lang.nesting": "Lists, maps or brackets are nested too deeply",
    "lang.not_convertible": "`decoy convert` cannot write a YAML pipeline as a `.decoy` program; the message gives the reason",
    "lang.not_utf8": "The pipeline file is not UTF-8 text",
    "lang.number": "A number is too large to hold",
    "lang.option_not_allowed": "The option has its own syntax, or is set by the statement itself",
    "lang.option_repeated": "An option or map key is given twice",
    "lang.orphans_missing": "The link does not say what happens to unmatched rows",
    "lang.positional_after_option": "A plain value follows a `key: value`",
    "lang.reference_not_allowed": "A `table.column` was given where the statement takes none",
    "lang.sample_rows": "A row count is not a whole number",
    "lang.setting_repeated": "A setting is given twice",
    "lang.shape_not_read": "An `as` clause is on a strategy that does not read the value",
    "lang.shape_unknown": "The word after `as` is not a shape, or a shape has the wrong arguments",
    "lang.shape_wrong_family": "An `as` clause names a shape the strategy cannot read",
    "lang.strategy_arguments": "A strategy was given more than one plain value",
    "lang.string_escape": "A backslash sequence in double quotes is not one the language reads",
    "lang.subset_condition": "A test uses an operator a subset cannot filter on",
    "lang.syntax": "A word or symbol is not where the language expects one",
    "lang.table_repeated": "Two tables have the same name",
    "lang.unknown_connector": "The source or target is not one the language has",
    "lang.unknown_generator": "The call is not a generator",
    "lang.unknown_strategy": "The name after `:` is not a strategy or a `let`",
    "lang.unprintable_name": "A name has a line break and cannot be written",
    "lang.unprintable_number": "A number is not finite and cannot be written",
    "lang.unreviewed": "A rule still ends with `?`",
    "lang.version": "The first line is not `decoy 1`",
}

_LOADER_CODES = frozenset(
    {
        "yaml.not_utf8",
        "yaml.parse_error",
        "yaml.empty",
        "yaml.not_mapping",
        "config.variable_token",
        "config.table_name_refused",
    }
)


# The codes the CLI's gate puts on a finding, spelled once. The emitters (the gate, the preflight
# checks, `extras`, the target-format rule) import them from here, and `decoy ci` builds its
# rule-id allowlist from `CLI_GATE_CODES`, so a code the gate emits cannot be missing from it.
COMPILE_ERROR = "compile_error"
COMPILE_WARNING = "compile_warning"
COMPILE_NEEDS_PROFILE = "compile.needs_profile"
PIPELINE_VALIDATION_ERROR = "pipeline.validation_error"
STATISTICAL_NUMERIC_RANGE_ONLY = "statistical_numeric_range_only"
VALIDATION_ERROR = "validation_error"
CLOUD_ENDPOINT_UNSUPPORTED = "cloud_endpoint_unsupported"
MISSING_EXTRA = "missing_extra"
TARGET_FORMAT_SUFFIX_MISMATCH = "target_format_suffix_mismatch"
TARGET_FORMAT_UNKNOWN = "target_format_unknown"
# Preflight check names that become finding codes.
CAPACITY_CHECK = "capacity.out_of_core_fk"
PLAN_UNCOMPILABLE_CHECK = "capacity.plan_uncompilable"
SOURCE_UNREADABLE_CHECK = "capacity.source_unreadable"
DECLARED_COLUMNS_CHECK = "source.declared_columns"
NATIVE_COMPANION_CHECK = "native.companion"
ADVICE_CODE = "capacity.memory"  # the memory line of `validate` is advice

CLI_GATE_CODES = frozenset(c for c in _LOADER_CODES) | {
    COMPILE_ERROR,
    COMPILE_WARNING,
    COMPILE_NEEDS_PROFILE,
    PIPELINE_VALIDATION_ERROR,
    STATISTICAL_NUMERIC_RANGE_ONLY,
    VALIDATION_ERROR,
    CLOUD_ENDPOINT_UNSUPPORTED,
    MISSING_EXTRA,
    TARGET_FORMAT_SUFFIX_MISMATCH,
    TARGET_FORMAT_UNKNOWN,
    CAPACITY_CHECK,
    PLAN_UNCOMPILABLE_CHECK,
    SOURCE_UNREADABLE_CHECK,
    DECLARED_COLUMNS_CHECK,
    NATIVE_COMPANION_CHECK,
    ADVICE_CODE,
}


def checked_text_codes() -> frozenset[str]:
    """Every code whose problem text may be shown: the loader's own and the language's."""
    return _LOADER_CODES | (frozenset(CODES) - {ENGINE_PROSE_CODE})


def is_checked_text_code(code: str) -> bool:
    """True when `code` may show its own text."""
    return code in _LOADER_CODES or (code in CODES and code != ENGINE_PROSE_CODE)


# What Decoy itself does not deliver: each code with its sentence, spelled here only.
# `decoy.notify` sends both and the CLI registers the codes as warnings. A sentence is built
# when asked, so the engine never loads here at import.
NOTIFY_NEEDS_ENCRYPTION = "notify_password_needs_encryption"
NOTIFY_BAD_CERTIFICATE = "notify_certificate_refused"
NOTIFY_TLS_FAILED = "notify_tls_failed"
NOTIFY_REDIRECTED = "notify_redirect_not_followed"
NOTIFY_INTERRUPTED = "notify_interrupted"


def _safe_text() -> type[SafeText]:
    from decoy_engine.safe_output import SafeText

    return SafeText


NOTIFY_REASONS: dict[str, Callable[[], object]] = {
    NOTIFY_NEEDS_ENCRYPTION: lambda: _safe_text().const(
        "the mail server offers no encrypted connection, so the password was not sent "
        "and no mail was sent"
    ),
    NOTIFY_BAD_CERTIFICATE: lambda: _safe_text().const(
        "the mail server's certificate could not be checked, so the password was not sent "
        "and no mail was sent"
    ),
    NOTIFY_TLS_FAILED: lambda: _safe_text().const(
        "the encrypted connection to the mail server failed, so no mail was sent"
    ),
    NOTIFY_REDIRECTED: lambda: _safe_text().const(
        "the server answered with a redirect, which is not followed"
    ),
    NOTIFY_INTERRUPTED: lambda: _safe_text().const(
        "the run was stopped during the send, so delivery is not confirmed"
    ),
}


def missed_words(reason: str | None) -> str:
    """The words between a channel and why. A send that was cut off may have arrived."""
    return "" if reason == NOTIFY_INTERRUPTED else " did not deliver"
