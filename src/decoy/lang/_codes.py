"""Every `lang.*` diagnostic of the Decoy language, in one place.

`CODES` maps each public code to a one-line meaning. A `Code` is one fixed message for a code
(a code may have more than one message). Every diagnostic is built from a `Code` through
`_errors.fail` or `_errors.diagnostic`, so a message is written once, holds only words of the
language and the names the caller passes in, and never a config value. No module writes a `lang.`
string or builds a `Diagnostic` itself; `tests/unit/lang/test_codes.py` fails when one does.

This module imports only the neutral code table `decoy._text_codes`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from decoy._text_codes import CODES as CODES
from decoy._text_codes import ENGINE_PROSE_CODE


class Code:
    """One public code and one fixed message, written once as typed text.

    `build(text, slots)` is called with the engine's `SafeText` class and the slots of the
    caller's fields (`_errors.diagnostic`). It returns the message from a string literal, so a
    message is never assembled from text read at run time. The `{name}` slots are filled by
    `_errors`, which turns each field into typed text through the one display rule."""

    __slots__ = ("build", "code")

    def __init__(self, code: str, build: Callable[[Any, Mapping[str, Any]], Any]) -> None:
        self.code = code
        self.build = build


# Codes of the pipeline-file loader (`decoy._config_file`), which reads the bytes before any
# language code can apply and so writes these two itself. It cannot import this module without
# loading the compiler for every YAML file.
LOADER_CODES = frozenset({"lang.empty", "lang.not_utf8"})

NUMBER_TOO_LARGE = Code("lang.number", lambda t, s: t.const("this number is too large to hold"))
STRING_ESCAPE = Code(
    "lang.string_escape",
    lambda t, s: t.const("this backslash sequence is not one the language reads"),
)
STRING_ESCAPE_HALF = Code(
    "lang.string_escape", lambda t, s: t.const("this `\\u` escape is half of a character")
)
SYNTAX_UNEXPECTED = Code(
    "lang.syntax", lambda t, s: t.literal_template("unexpected {found}", texts=s)
)
SYNTAX_MAP_IN_EXPRESSION = Code(
    "lang.syntax",
    lambda t, s: t.literal_template("an expression cannot hold a `{{...}}` map", texts=s),
)
VERSION = Code("lang.version", lambda t, s: t.const("this language version is not supported"))
NAME_EMPTY = Code("lang.name_empty", lambda t, s: t.const("a name cannot be empty"))
NESTING = Code("lang.nesting", lambda t, s: t.const("the program is nested too deeply"))
SETTING_REPEATED = Code(
    "lang.setting_repeated", lambda t, s: t.literal_template("`{setting}` is set twice", texts=s)
)
TABLE_REPEATED = Code(
    "lang.table_repeated",
    lambda t, s: t.literal_template("table `{table}` is declared twice", texts=s),
)
BLOCK_REPEATED = Code(
    "lang.block_repeated", lambda t, s: t.literal_template("`{kind}` is written twice", texts=s)
)
BLOCK_REPEATED_NAMESPACE = Code(
    "lang.block_repeated",
    lambda t, s: t.const("this namespace is declared twice"),
)
BLOCK_REPEATED_LINK = Code(
    "lang.block_repeated", lambda t, s: t.const("this link already has a direction")
)
BLOCK_ARGUMENTS = Code(
    "lang.block_arguments",
    lambda t, s: t.literal_template("`{kind}` takes {count} plain value(s): {takes}", texts=s),
)
BLOCK_ARGUMENTS_BUDGET = Code(
    "lang.block_arguments", lambda t, s: t.const("`budget` takes `key: value` options only")
)
REFERENCE_NOT_ALLOWED = Code(
    "lang.reference_not_allowed",
    lambda t, s: t.literal_template("`{kind}` does not take a `table.column`", texts=s),
)
EXPECT_ARGUMENT = Code(
    "lang.expect_argument", lambda t, s: t.const("a check takes columns and settings")
)
OPTION_NOT_AN_OPTION = Code(
    "lang.option_not_allowed", lambda t, s: t.literal_template("`{key}` is not an option", texts=s)
)
OPTION_NOT_AS_OPTION = Code(
    "lang.option_not_allowed",
    lambda t, s: t.literal_template("`{key}` is not written as an option", texts=s),
)
OPTION_NOT_IN_SETTINGS = Code(
    "lang.option_not_allowed",
    lambda t, s: t.literal_template("`{key}` is not written in `settings`", texts=s),
)
OPTION_NOT_IN_OPTIONS = Code(
    "lang.option_not_allowed",
    lambda t, s: t.literal_template("`{key}` is not written in `options`", texts=s),
)
OPTION_SET_BY_CONNECTOR = Code(
    "lang.option_not_allowed",
    lambda t, s: t.literal_template("`{key}` is set by `{connector}` itself", texts=s),
)
OPTION_REPEATED = Code(
    "lang.option_repeated", lambda t, s: t.literal_template("`{key}` is given twice", texts=s)
)
OPTION_SET_BY_STATEMENT = Code(
    "lang.option_repeated",
    lambda t, s: t.literal_template("`{key}` is already set by this statement", texts=s),
)
MAP_KEY_REPEATED = Code(
    "lang.option_repeated", lambda t, s: t.const("a key is given twice in this map")
)
POSITIONAL_AFTER_OPTION = Code(
    "lang.positional_after_option",
    lambda t, s: t.const("a plain value cannot follow a `key: value` option"),
)
SHAPE_UNKNOWN = Code(
    "lang.shape_unknown",
    lambda t, s: t.const(
        '`as` takes `date("...")`, `integer`, `decimal(precision: p, scale: s)` or `text`'
    ),
)
SHAPE_ARGUMENTS = Code(
    "lang.shape_unknown", lambda t, s: t.literal_template("`as {shape}` takes {takes}", texts=s)
)
SHAPE_NOT_READ = Code(
    "lang.shape_not_read",
    lambda t, s: t.literal_template(
        "`{strategy}` reads no date or number, so the only `as` it takes is `text`", texts=s
    ),
)
SHAPE_WRONG_FAMILY = Code(
    "lang.shape_wrong_family",
    lambda t, s: t.literal_template(
        "`{strategy}` cannot read a column that is `as {shape}`", texts=s
    ),
)
UNKNOWN_STRATEGY = Code(
    "lang.unknown_strategy",
    lambda t, s: t.literal_template("`{name}` is not a strategy or a `let` name", texts=s),
)
STRATEGY_ARGUMENTS = Code(
    "lang.strategy_arguments",
    lambda t, s: t.literal_template(
        "`{strategy}` takes at most one plain value, the provider", texts=s
    ),
)
COLUMN_REPEATED = Code(
    "lang.column_repeated",
    lambda t, s: t.literal_template(
        "column `{column}` already has a {what} on line {line}", texts=s
    ),
)
COLUMN_REPEATED_GENERATED = Code(
    "lang.column_repeated",
    lambda t, s: t.literal_template("column `{column}` is already defined on line {line}", texts=s),
)
GROUP_TOO_SMALL = Code(
    "lang.group_too_small",
    lambda t, s: t.literal_template("a `{{...}}` group needs at least two columns", texts=s),
)
KEEP_NOT_IN_GROUP = Code(
    "lang.keep_not_in_group",
    lambda t, s: t.literal_template(
        "`keep` must name a column of the `{{...}}` group that the provider can keep", texts=s
    ),
)
LET_REPEATED = Code(
    "lang.let_repeated", lambda t, s: t.literal_template("`{name}` is defined twice", texts=s)
)
LET_SHADOWS_STRATEGY = Code(
    "lang.let_shadows_strategy",
    lambda t, s: t.literal_template(
        "`{name}` is a strategy and cannot be reused as a `let` name", texts=s
    ),
)
LET_MODIFIED = Code(
    "lang.let_modified",
    lambda t, s: t.literal_template("`{name}` is a `let` name and is used as it is", texts=s),
)
UNKNOWN_CONNECTOR = Code(
    "lang.unknown_connector",
    lambda t, s: t.literal_template(
        "`{connector}` is not a {role} this version of the language can write", texts=s
    ),
)
CONNECTOR_OPTION_REQUIRED = Code(
    "lang.connector_option_required",
    lambda t, s: t.literal_template(
        "`{connector}` as a source must say `{written}: true` or `{written}: false`", texts=s
    ),
)
CONNECTOR_ARGUMENTS = Code(
    "lang.connector_arguments",
    lambda t, s: t.literal_template(
        "`{connector}` takes {count} plain value(s): {wanted}", texts=s
    ),
)
FORMAT_UNKNOWN = Code(
    "lang.format_unknown",
    lambda t, s: t.literal_template(
        "cannot tell the file format of this {role} from its name", texts=s
    ),
)
GENERATOR_IN_MASKED_TABLE = Code(
    "lang.generator_in_masked_table",
    lambda t, s: t.const("a masked table can only define a column from an expression"),
)
GENERATOR_IN_MASKED_TABLE_CALL = Code(
    "lang.generator_in_masked_table",
    lambda t, s: t.literal_template(
        "`{called}` is a generator; a masked table can only define a column from an expression",
        texts=s,
    ),
)
LINK_UNKNOWN_TABLE = Code(
    "lang.link_unknown_table",
    lambda t, s: t.literal_template("`{parent}` is not a table of this pipeline", texts=s),
)
LINK_UNKNOWN_COLUMN = Code(
    "lang.link_unknown_column",
    lambda t, s: t.literal_template("table `{parent}` has no rule for column `{column}`", texts=s),
)
LINK_ARITY = Code(
    "lang.link_arity",
    lambda t, s: t.literal_template(
        "{columns} column(s) cannot follow a key of {keys} column(s)", texts=s
    ),
)
LINK_NEEDS_NAMESPACE = Code(
    "lang.link_needs_namespace",
    lambda t, s: t.literal_template("the parent key `{parent}.{key}` has no namespace", texts=s),
)
ORPHANS_MISSING = Code(
    "lang.orphans_missing",
    lambda t, s: t.const("this link does not say what happens to rows with no matching parent"),
)
UNKNOWN_GENERATOR = Code(
    "lang.unknown_generator",
    lambda t, s: t.literal_template("`{word}` is not a generator", texts=s),
)
GENERATOR_ARGUMENTS = Code(
    "lang.generator_arguments",
    lambda t, s: t.literal_template(
        "`{kind}` takes at most {count} plain value(s): {takes}", texts=s
    ),
)
GENERATOR_ARGUMENT_BARE = Code(
    "lang.generator_argument",
    lambda t, s: t.literal_template(
        "`{word}` is a generator and is written as a call with plain values", texts=s
    ),
)
GENERATOR_ARGUMENT_OPTIONS = Code(
    "lang.generator_argument",
    lambda t, s: t.literal_template(
        "`key: value` options and `{{...}}` maps belong to a generator call", texts=s
    ),
)
GENERATOR_ARGUMENT_VALUES = Code(
    "lang.generator_argument",
    lambda t, s: t.const("a generator takes plain values: numbers, text, words, lists and maps"),
)
SAMPLE_ROWS = Code("lang.sample_rows", lambda t, s: t.const("a row count is a whole number"))
SUBSET_CONDITION = Code(
    "lang.subset_condition",
    lambda t, s: t.literal_template(
        "`{operator}` is not a comparison a subset can filter on", texts=s
    ),
)
CONFIG = Code(ENGINE_PROSE_CODE, lambda t, s: t.const("the engine refused the compiled pipeline"))
EXPRESSION = Code(
    "lang.expression", lambda t, s: t.const("this expression cannot be written in the language")
)
UNREVIEWED = Code(
    "lang.unreviewed", lambda t, s: t.const("this rule was inferred and has not been reviewed")
)
FORMAT = Code(
    "lang.format",
    lambda t, s: t.const("formatting would change this program; the file is left as it is"),
)
CONVERT_MAP_KEY = Code(
    "lang.convert", lambda t, s: t.const("a map key that is not text cannot be written")
)
CONVERT_VALUE_NULL = Code(
    "lang.convert", lambda t, s: t.const("a null or non-finite value cannot be written")
)
CONVERT_VALUE_KIND = Code(
    "lang.convert", lambda t, s: t.const("this kind of value cannot be written")
)
CONVERT_EXPRESSION_TEXT = Code("lang.convert", lambda t, s: t.const("an expression must be text"))
CONVERT_EXPRESSION = Code(
    "lang.convert", lambda t, s: t.const("this expression cannot be written in the language")
)
CONVERT_EXPRESSION_CHANGED = Code(
    "lang.convert",
    lambda t, s: t.const(
        "this expression holds a comment or a number spelling the language does not keep"
    ),
)
CONVERT_NO_CONNECTOR = Code(
    "lang.convert",
    lambda t, s: t.const("this kind of source or target has no connector in the language"),
)
CONVERT_PROVIDER_CLASH = Code(
    "lang.convert",
    lambda t, s: t.const("a provider option with the name of a column setting cannot be written"),
)
CONVERT_SORT_DIRECTIONS = Code(
    "lang.convert", lambda t, s: t.const("a sort needs one direction for each key")
)
CONVERT_NEEDS_SOURCE_TARGET = Code(
    "lang.convert", lambda t, s: t.const("a masked table needs both a source and a target")
)
CONVERT_GENERATED_TABLE = Code(
    "lang.convert", lambda t, s: t.const("a generated table needs a target and takes no transforms")
)
CONVERT_SETTING_ONE_VALUE = Code(
    "lang.convert", lambda t, s: t.const("this setting has one value in the language")
)
CONVERT_NAMESPACE = Code(
    "lang.convert", lambda t, s: t.const("a namespace is declared for `table.column` names")
)
CONVERT_SEED_KIND = Code(
    "lang.convert", lambda t, s: t.const("a subset seed of this kind cannot be written")
)
CONVERT_TEST_KIND = Code(
    "lang.convert", lambda t, s: t.const("a test of this kind cannot be written")
)
CONVERT_TEST_SHAPE = Code("lang.convert", lambda t, s: t.const("this test cannot be written"))
CONVERT_EDGE = Code("lang.convert", lambda t, s: t.const("an edge is `parent.key -> child.key`"))
CONVERT_VERSION = Code(
    "lang.convert",
    lambda t, s: t.literal_template("only config version {version} can be converted", texts=s),
)
CONVERT_STRAY = Code(
    "lang.convert", lambda t, s: t.const("this entry is for a table that is not declared")
)
CONVERT_INVALID = Code("lang.convert", lambda t, s: t.const("the config does not validate"))
CONVERT_LANGUAGE = Code(
    "lang.convert",
    lambda t, s: t.literal_template("the language cannot write this config: {reason}", texts=s),
)
CONVERT_NESTING = Code(
    "lang.convert", lambda t, s: t.const("the config is nested too deeply to write")
)
CONVERT_SHAPE = Code(
    "lang.convert", lambda t, s: t.const("the config has a shape this writer cannot read")
)
CONVERT_REVIEW_MARK = Code(
    "lang.convert",
    lambda t, s: t.const(
        "a review note names a column that cannot carry a mark, or is not one line"
    ),
)
CONVERT_DIFFERS = Code(
    "lang.convert", lambda t, s: t.const("the program for this would not compile back to it")
)
NOT_CONVERTIBLE = Code("lang.not_convertible", lambda t, s: t.literal_template("{reason}", texts=s))
UNPRINTABLE_NAME_EMPTY = Code(
    "lang.unprintable_name", lambda t, s: t.const("a name cannot be empty")
)
UNPRINTABLE_NAME_CHARS = Code(
    "lang.unprintable_name", lambda t, s: t.const("a name with a line break cannot be written")
)
UNPRINTABLE_NUMBER = Code(
    "lang.unprintable_number", lambda t, s: t.const("a number that is not finite cannot be written")
)

DESCRIPTORS: tuple[Code, ...] = (
    NUMBER_TOO_LARGE,
    STRING_ESCAPE,
    STRING_ESCAPE_HALF,
    SYNTAX_UNEXPECTED,
    SYNTAX_MAP_IN_EXPRESSION,
    VERSION,
    NAME_EMPTY,
    NESTING,
    SETTING_REPEATED,
    TABLE_REPEATED,
    BLOCK_REPEATED,
    BLOCK_REPEATED_NAMESPACE,
    BLOCK_REPEATED_LINK,
    BLOCK_ARGUMENTS,
    BLOCK_ARGUMENTS_BUDGET,
    REFERENCE_NOT_ALLOWED,
    EXPECT_ARGUMENT,
    OPTION_NOT_AN_OPTION,
    OPTION_NOT_AS_OPTION,
    OPTION_NOT_IN_SETTINGS,
    OPTION_NOT_IN_OPTIONS,
    OPTION_SET_BY_CONNECTOR,
    OPTION_REPEATED,
    OPTION_SET_BY_STATEMENT,
    MAP_KEY_REPEATED,
    POSITIONAL_AFTER_OPTION,
    SHAPE_UNKNOWN,
    SHAPE_ARGUMENTS,
    SHAPE_NOT_READ,
    SHAPE_WRONG_FAMILY,
    UNKNOWN_STRATEGY,
    STRATEGY_ARGUMENTS,
    COLUMN_REPEATED,
    COLUMN_REPEATED_GENERATED,
    GROUP_TOO_SMALL,
    KEEP_NOT_IN_GROUP,
    LET_REPEATED,
    LET_SHADOWS_STRATEGY,
    LET_MODIFIED,
    UNKNOWN_CONNECTOR,
    CONNECTOR_OPTION_REQUIRED,
    CONNECTOR_ARGUMENTS,
    FORMAT_UNKNOWN,
    GENERATOR_IN_MASKED_TABLE,
    GENERATOR_IN_MASKED_TABLE_CALL,
    LINK_UNKNOWN_TABLE,
    LINK_UNKNOWN_COLUMN,
    LINK_ARITY,
    LINK_NEEDS_NAMESPACE,
    ORPHANS_MISSING,
    UNKNOWN_GENERATOR,
    GENERATOR_ARGUMENTS,
    GENERATOR_ARGUMENT_BARE,
    GENERATOR_ARGUMENT_OPTIONS,
    GENERATOR_ARGUMENT_VALUES,
    SAMPLE_ROWS,
    SUBSET_CONDITION,
    CONFIG,
    EXPRESSION,
    UNREVIEWED,
    FORMAT,
    CONVERT_MAP_KEY,
    CONVERT_VALUE_NULL,
    CONVERT_VALUE_KIND,
    CONVERT_EXPRESSION_TEXT,
    CONVERT_EXPRESSION,
    CONVERT_EXPRESSION_CHANGED,
    CONVERT_NO_CONNECTOR,
    CONVERT_PROVIDER_CLASH,
    CONVERT_SORT_DIRECTIONS,
    CONVERT_NEEDS_SOURCE_TARGET,
    CONVERT_GENERATED_TABLE,
    CONVERT_SETTING_ONE_VALUE,
    CONVERT_NAMESPACE,
    CONVERT_SEED_KIND,
    CONVERT_TEST_KIND,
    CONVERT_TEST_SHAPE,
    CONVERT_EDGE,
    CONVERT_VERSION,
    CONVERT_STRAY,
    CONVERT_INVALID,
    CONVERT_LANGUAGE,
    CONVERT_NESTING,
    CONVERT_SHAPE,
    CONVERT_DIFFERS,
    CONVERT_REVIEW_MARK,
    NOT_CONVERTIBLE,
    UNPRINTABLE_NAME_EMPTY,
    UNPRINTABLE_NAME_CHARS,
    UNPRINTABLE_NUMBER,
)
