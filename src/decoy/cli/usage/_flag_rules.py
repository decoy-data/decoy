"""The one table of flag rules, and the check that applies it.

A rule is a fact about the command line alone: two flags that cannot go together (`exclusive`), a
flag that needs another (`requires`), or a flag a command needs unless another is given
(`unless`), or a flag that needs at least one of several others (`requires_any`, n-ary). A refusal needs no file, config or secret, so it is a usage error (exit 2) and it
comes before anything is read. A new flag-pair check goes in a row here, not in a handler
(`tests/sentry/cli_text/test_flag_rules_choke_point.py` fails on conflict wording elsewhere).
A few older handler checks have not moved yet (those that read a file or the config).

An operand is the option spelling a command declares (`--native`), the name of an argument
(`config`), or a spelling with a value (`--output=-`: given only with that value). `path` is the
public command path (`run`, `report fidelity`); `*` means every command that declares all of the
row's operands. A flag counts as given only when its value came from the command line and is not
off: a default or an environment value never triggers a rule. For a `--yes/--no` pair either
spelling is an operand: `--no-header` is given when the command line said the off side. The text names the operands and
nothing the user typed. `code` is the reason code of the `--json` document.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

import typer

from decoy._safe_messages import joined, token_text
from decoy.ui.usage_text import TypedBadParameter

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

Kind = Literal["exclusive", "requires", "unless", "requires_any", "covered"]

# The reason codes this table writes. The codes without a `usage.` prefix are older than the
# table (the run, fit and native refusals) and keep their names.
NATIVE_FLAG_CONFLICT = "native_flag_conflict"
QUIET_VERBOSE = "usage.quiet_verbose"
JSON_QUIET = "usage.json_quiet"
ALL_NAMES_ONE_FILE = "usage.all_names_one_file"
ALL_TAKES_NO_NAME = "usage.all_takes_no_name"
CHUNKED_REPORT = "usage.chunked_report"
CHUNKED_VAULT = "usage.chunked_vault"
DUCKDB_EVIDENCE_OUT = "usage.duckdb_evidence_out"
SAMPLE_FLAG = "usage.sample_flag"
SAMPLE_ROOT_NEEDS_SAMPLE = "usage.sample_root_needs_sample"
ROWS_FLAG = "usage.rows_flag"
EXPLAIN_PLAN_FLAG = "usage.explain_plan_flag"
FMT_WRITE_CHECK = "usage.fmt_write_check"
COMPILE_PROFILE = "usage.compile_profile"
LIBRARY_REF_FILTERS = "usage.library_ref_filters"
FIDELITY_MIN_FLAGS = "usage.fidelity_min_flags"
SCAN_STREAM_JSON = "usage.scan_stream_json"
SCAN_STREAM_QUIET = "usage.scan_stream_quiet"
SUBSET_NEEDS_OUTPUT = "subset_cli_missing_out"
INIT_NAME_OR_FILES = "usage.init_name_or_files"
DP_DELTA_REQUIRED = "dp_mode_delta_required"
DP_PARSE_DATES = "dp_mode_parse_dates_unsupported"
DP_PRESERVE_DATE = "dp_usage_preserve_date"
DP_JOINT = "dp_mode_joint_unsupported"
DP_ROWS = "dp_mode_rows_unsupported"
DP_FANOUT = "dp_mode_fanout_unsupported"
DP_INCLUDE_VALUES = "dp_usage_include_values"
DP_DECLARED_TYPES = "dp_mode_declared_types_unsupported"
FIT_JOINT_MAX_CELLS = "fit_joint_max_cells_needs_joint"
DP_NOT_SELECTED = "dp_mode_not_selected"
DP_NO_CARRIERS = "dp_mode_no_carriers"
FIT_PRESERVE_DATE = "fit_preserve_date_needs_include_values"
FIT_PRESERVE_PARSE_DATES = "fit_preserve_date_needs_parse_dates"
CONVERT_JSON_OUTPUT = "usage.convert_json_needs_output"
SETUP_NER_FROM = "usage.setup_ner_from_needs_install"
INIT_STDOUT_JSON = "usage.init_stdout_json"
INIT_PRESET_SCAN_FLAG = "usage.init_preset_scan_flag"
SCAN_DIFF_LATEST = "usage.scan_diff_latest"
SHOW_YAML_TEMPLATE = "usage.show_yaml_template"
COLUMN_NAMES_NO_HEADER = "usage.column_names_need_no_header"
NATIVE_NOT_A_CANDIDATE = "native_require_not_a_candidate"


@dataclass(frozen=True)
class FlagRule:
    """One row: the operands of `flags` under `kind`, in command `path`.

    `covered`: every column of `flags[0]` (a repeated `COLUMN=...` option) is a column of at
    least one of the others.

    `requires_any`: `flags[0]` needs at least one of the others (two or more).

    `covered` and `requires_any` are n-ary. Every other kind takes exactly two operands."""

    path: str
    kind: Kind
    flags: tuple[str, ...]
    code: str


def _exclusive(path: str, first: str, others: Iterable[str], code: str) -> list[FlagRule]:
    return [FlagRule(path, "exclusive", (first, other), code) for other in others]


FLAG_RULES: tuple[FlagRule, ...] = (
    *_exclusive("*", "--quiet", ["--verbose"], QUIET_VERBOSE),
    *_exclusive("*", "--json", ["--quiet"], JSON_QUIET),
    *_exclusive("run", "--native", ["--no-native"], NATIVE_FLAG_CONFLICT),
    *_exclusive("run", "--native", ["--chunked"], NATIVE_NOT_A_CANDIDATE),
    *_exclusive(
        "run",
        "--all",
        ["--evidence-out", "--integrity-out", "--vault", "--result", "--out-dir", "--sample-root"],
        ALL_NAMES_ONE_FILE,
    ),
    *_exclusive("run", "--all", ["config"], ALL_TAKES_NO_NAME),
    *_exclusive(
        "run",
        "--chunked",
        ["--fidelity", "--check-output", "--check-output-enforce"],
        CHUNKED_REPORT,
    ),
    *_exclusive("run", "--chunked", ["--vault"], CHUNKED_VAULT),
    *_exclusive("run", "--duckdb-source", ["--evidence-out"], DUCKDB_EVIDENCE_OUT),
    *_exclusive(
        "run",
        "--sample",
        [
            "--rows",
            "--chunked",
            "--chunk-size",
            "--vault",
            "--evidence-out",
            "--integrity-out",
            "--notify",
            "--duckdb-source",
            "--out-dir",
        ],
        SAMPLE_FLAG,
    ),
    FlagRule("run", "requires", ("--sample-root", "--sample"), SAMPLE_ROOT_NEEDS_SAMPLE),
    *_exclusive(
        "run",
        "--rows",
        [
            "--chunked",
            "--chunk-size",
            "--evidence-out",
            "--integrity-out",
            "--notify",
            "--vault",
            "--fidelity",
            "--explain-plan",
            "--check-output",
            "--check-output-enforce",
            "--native",
            "--duckdb-source",
            "--out-dir",
        ],
        ROWS_FLAG,
    ),
    # A plan writes no file, no sample and runs no child: each of these does one of those.
    *_exclusive(
        "run",
        "--explain-plan",
        ["--evidence-out", "--integrity-out", "--notify", "--vault", "--result", "--sample"],
        EXPLAIN_PLAN_FLAG,
    ),
    FlagRule("run", "exclusive", ("--all", "--explain-plan"), EXPLAIN_PLAN_FLAG),
    *_exclusive("fmt", "--write", ["--check"], FMT_WRITE_CHECK),
    *_exclusive("validate compile", "--no-profile", ["--profile"], COMPILE_PROFILE),
    *_exclusive("library export", "--ref", ["--kind", "--since"], LIBRARY_REF_FILTERS),
    *_exclusive("report fidelity", "--min-grade", ["--min-score"], FIDELITY_MIN_FLAGS),
    FlagRule("scan", "exclusive", ("--output=-", "--json"), SCAN_STREAM_JSON),
    FlagRule("scan", "exclusive", ("--output=-", "--quiet"), SCAN_STREAM_QUIET),
    FlagRule("subset", "unless", ("--output", "--dry-run"), SUBSET_NEEDS_OUTPUT),
    FlagRule("fit", "requires", ("--epsilon", "--delta"), DP_DELTA_REQUIRED),
    FlagRule("fit", "exclusive", ("--epsilon", "--parse-dates"), DP_PARSE_DATES),
    FlagRule("fit", "exclusive", ("--epsilon", "--preserve-date"), DP_PRESERVE_DATE),
    FlagRule("fit", "exclusive", ("--epsilon", "--joint"), DP_JOINT),
    FlagRule("fit", "exclusive", ("--epsilon", "--rows"), DP_ROWS),
    FlagRule("fit", "exclusive", ("--epsilon", "--fanout"), DP_FANOUT),
    FlagRule("fit", "exclusive", ("--epsilon", "--include-values"), DP_INCLUDE_VALUES),
    # `--epsilon` first: its carrier flags are how a DP fit declares a column.
    *_exclusive(
        "fit", "--epsilon", ["--integer", "--decimal", "--date", "--text"], DP_DECLARED_TYPES
    ),
    FlagRule("fit", "requires", ("--joint-max-cells", "--joint"), FIT_JOINT_MAX_CELLS),
    # After the `--epsilon` rows above, so a DP fit reports its own conflict first.
    FlagRule("fit", "requires", ("--preserve-date", "--include-values"), FIT_PRESERVE_DATE),
    FlagRule(
        "fit",
        "covered",
        ("--preserve-date", "--parse-dates", "--date"),
        FIT_PRESERVE_PARSE_DATES,
    ),
    FlagRule("fit", "requires", ("--delta", "--epsilon"), DP_NOT_SELECTED),
    FlagRule("fit", "requires", ("--dp-number", "--epsilon"), DP_NOT_SELECTED),
    FlagRule("fit", "requires", ("--dp-flag", "--epsilon"), DP_NOT_SELECTED),
    FlagRule("fit", "requires", ("--dp-text", "--epsilon"), DP_NOT_SELECTED),
    FlagRule("fit", "requires", ("--dp-allow-omit", "--epsilon"), DP_NOT_SELECTED),
    FlagRule(
        "fit",
        "requires_any",
        ("--epsilon", "--dp-number", "--dp-flag", "--dp-text"),
        DP_NO_CARRIERS,
    ),
    FlagRule("convert", "requires", ("--json", "--output"), CONVERT_JSON_OUTPUT),
    FlagRule("setup", "exclusive", ("--ner-from", "--ner=skip"), SETUP_NER_FROM),
    FlagRule("init", "exclusive", ("--output=-", "--json"), INIT_STDOUT_JSON),
    *_exclusive(
        "init",
        "--preset",
        [
            "--has-header",
            "--no-header",
            "--column-names",
            "--format",
            "--layout",
            "--rows",
            "--detectors",
            "--ner-model",
        ],
        INIT_PRESET_SCAN_FLAG,
    ),
    *_exclusive("scan diff", "--latest", ["old", "new"], SCAN_DIFF_LATEST),
    FlagRule("show", "requires", ("--yaml", "kind=template"), SHOW_YAML_TEMPLATE),
    FlagRule("*", "requires", ("--column-names", "--no-header"), COLUMN_NAMES_NO_HEADER),
)

REASON_CODES: frozenset[str] = frozenset({*(rule.code for rule in FLAG_RULES), INIT_NAME_OR_FILES})


class _Param(Protocol):
    """The part of a Click parameter this module reads (Typer bundles its own Click)."""

    @property
    def name(self) -> str | None: ...
    @property
    def opts(self) -> Sequence[str]: ...
    @property
    def secondary_opts(self) -> Sequence[str]: ...
    @property
    def human_readable_name(self) -> str: ...


def _templates() -> dict[Kind, Callable[[str, str], SafeText]]:
    """One literal template per kind, so the text is fixed and holds only operand names."""
    from decoy_engine.safe_output import SafeText

    def exclusive(first: str, second: str) -> SafeText:
        return SafeText.literal_template(
            "{first} and {second} are mutually exclusive.",
            texts={"first": token_text(first), "second": token_text(second)},
        )

    def requires(first: str, second: str) -> SafeText:
        return SafeText.literal_template(
            "{first} needs {second}.",
            texts={"first": token_text(first), "second": token_text(second)},
        )

    def unless(first: str, second: str) -> SafeText:
        return SafeText.literal_template(
            "{first} is needed unless {second} is given.",
            texts={"first": token_text(first), "second": token_text(second)},
        )

    return {
        "exclusive": exclusive,
        "requires": requires,
        "unless": unless,
    }


def _or_text(names: Sequence[str]) -> SafeText:
    """`a, b or c` from one or more operand names, built from fixed templates."""
    from decoy_engine.safe_output import SafeText

    *head, last = (token_text(name) for name in names)
    if not head:
        return last
    return SafeText.literal_template("{head} or {last}", texts={"head": joined(head), "last": last})


def _any_text(first: str, others: Sequence[str]) -> SafeText:
    """`first needs one of a, b or c.` for two or more alternatives."""
    from decoy_engine.safe_output import SafeText

    return SafeText.literal_template(
        "{first} needs one of {rest}.",
        texts={"first": token_text(first), "rest": _or_text(others)},
    )


def _covered_text(first: str, others: Sequence[str]) -> SafeText:
    """`first needs each column named in a or b.`"""
    from decoy_engine.safe_output import SafeText

    return SafeText.literal_template(
        "{first} needs each column named in {rest}.",
        texts={"first": token_text(first), "rest": _or_text(others)},
    )


class FlagRuleRefusal(TypedBadParameter):
    """A usage error for a flag rule. `reason_code` is the code the usage boundary writes."""

    def __init__(
        self, rule: FlagRule, names: tuple[str, ...], *, ctx: typer.Context | None = None
    ) -> None:
        self.reason_code = rule.code
        if rule.kind == "requires_any":
            super().__init__(lambda: _any_text(names[0], names[1:]), ctx=ctx)
            return
        if rule.kind == "covered":
            super().__init__(lambda: _covered_text(names[0], names[1:]), ctx=ctx)
            return
        first, second = names
        super().__init__(
            lambda: _templates()[rule.kind](first, second),
            ctx=ctx,
        )


class NameOrFilesRefusal(TypedBadParameter):
    """`decoy init` was given a NAME and data files together. Whether a token is a data file
    depends on the disk, so `init` decides it; the wording and code live here."""

    def __init__(self, *, ctx: typer.Context | None = None) -> None:
        self.reason_code = INIT_NAME_OR_FILES
        super().__init__(
            lambda: _name_or_files_text(),
            ctx=ctx,
        )


def _name_or_files_text() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return SafeText.const("Give one NAME, or only data files; not both.")


def _param(command: object, operand: str) -> _Param | None:
    """The parameter `command` declares for `operand` (a spelling, an argument name, or either
    with `=value`), or None."""
    word = operand.partition("=")[0]
    for param in getattr(command, "params", ()):
        if word in (*param.opts, *param.secondary_opts):
            return param  # type: ignore[no-any-return]
        if not word.startswith("-") and param.name == word:
            return param  # type: ignore[no-any-return]
    return None


def _spelling(param: _Param, operand: str) -> str:
    """How the refusal names a parameter: the spelling the row uses (without its `=value`: the
    slot takes a closed word and `=` is not one), else its longest option spelling, else
    its argument name."""
    word = operand.partition("=")[0]
    opts = [o for o in param.opts if isinstance(o, str)]
    if word in (*opts, *param.secondary_opts):
        return word
    return max(opts, key=len) if opts else str(param.human_readable_name)


def preserve_date_column(spec: str) -> str:
    """The column of a `COLUMN=YYYY-MM-DD` declaration, split at the last `=`; empty when the
    spec has no column or no day (its shape is the command's own refusal)."""
    column, _, day = spec.rpartition("=")
    return column if day else ""


def date_flag_column(operand: str) -> str:
    """The column of a `--date` operand, `COLUMN` or `COLUMN=FORMAT`: the text before the last
    `=`, or the whole operand when it has none."""
    column, equals, _ = operand.rpartition("=")
    return column if equals else operand


def _whole_column(operand: str) -> tuple[str, ...]:
    return (operand,)


def _declared_column_parts(operand: str) -> tuple[str, ...]:
    return (date_flag_column(operand),)


def _dp_number_column(operand: str) -> tuple[str, ...]:
    return (operand.partition(":")[0].strip(),)


def _joint_columns(operand: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in operand.split(",") if part.strip())


# The columns each repeatable option of a command names inside its operand, recorded with the
# operand so a slot withholds a column name however it was typed. Keyed by command path and
# option: `--joint` of `report fidelity` is not a row.
OPERAND_COLUMNS: Mapping[tuple[str, str], Callable[[str], tuple[str, ...]]] = {
    ("fit", "--parse-dates"): _whole_column,
    ("fit", "--integer"): _whole_column,
    ("fit", "--decimal"): _declared_column_parts,
    ("fit", "--date"): _declared_column_parts,
    ("fit", "--text"): _whole_column,
    ("fit", "--joint"): _joint_columns,
    ("fit", "--dp-number"): _dp_number_column,
    ("fit", "--dp-flag"): _whole_column,
    ("fit", "--dp-text"): _whole_column,
    ("fit", "--fanout"): _whole_column,
    ("fit", "--preserve-date"): _declared_column_parts,
}


# How a `covered` operand's value names a column; any other operand's value is the column.
_COLUMN_OF: dict[str, Callable[[str], str]] = {
    "--preserve-date": preserve_date_column,
    "--date": date_flag_column,
}


def _columns(ctx: typer.Context, param: _Param, operand: str) -> Iterable[str]:
    column_of = _COLUMN_OF.get(operand, str)
    return (column_of(value) for value in ctx.params.get(param.name or "") or ())


def _uncovered(ctx: typer.Context, params: Sequence[_Param], operands: Sequence[str]) -> bool:
    """Whether a column of the first operand is a column of none of the others."""
    named = {
        column
        for param, operand in zip(params[1:], operands[1:], strict=True)
        for column in _columns(ctx, param, operand)
    }
    return any(column and column not in named for column in _columns(ctx, params[0], operands[0]))


def is_stdout_output(value: object) -> bool:
    """Whether an `--output` value names stdout. The one reading of "-": `-` and `./-` both mean
    it, so the table row `--output=-` and the scan handler cannot disagree."""
    return value is not None and str(Path(str(value))) == "-"


def _given(ctx: typer.Context, param: _Param, operand: str) -> bool:
    """Whether the user gave `operand` on the command line, and not as off or empty."""
    name = param.name or ""
    word = operand.partition("=")[0]
    # Compared by the public name, so enums of different Click installations never mix.
    if getattr(ctx.get_parameter_source(name), "name", None) != "COMMANDLINE":
        return False
    value = ctx.params.get(name)
    if "=" in operand:
        expected = operand.partition("=")[2]
        if expected == "-":
            return is_stdout_output(value)
        return str(getattr(value, "value", value)) == expected
    if word in param.secondary_opts:  # the off side of a `--on/--off` pair
        return value is False
    return not (value is None or value is False or (isinstance(value, (list, tuple)) and not value))


def check_flag_rules(ctx: typer.Context, path: str, rules: Sequence[FlagRule] = FLAG_RULES) -> None:
    """Raise `FlagRuleRefusal` for the first row `ctx` breaks. Never reads a file.

    `ctx` is a parsed leaf context and `path` its public command path. Shell completion
    (`resilient_parsing`) is never refused. A row whose operand the command does not declare does
    not apply (the table test fails for a named command that lost an option).
    """
    if ctx.resilient_parsing:
        return
    for rule in rules:
        if rule.path not in ("*", path):
            continue
        params = [_param(ctx.command, o) for o in rule.flags]
        if any(p is None for p in params):
            continue
        given = [_given(ctx, p, o) for p, o in zip(params, rule.flags, strict=True) if p]
        wanted, rest = given[0], given[1:]
        if rule.kind == "covered":
            broken = wanted and _uncovered(ctx, [p for p in params if p is not None], rule.flags)
        elif rule.kind == "unless":
            broken = not wanted and not rest[0]
        elif rule.kind == "requires":
            broken = wanted and not rest[0]
        elif rule.kind == "requires_any":
            broken = wanted and not any(rest)
        else:
            broken = wanted and rest[0]
        if broken:
            names = tuple(
                _spelling(p, o) for p, o in zip(params, rule.flags, strict=True) if p is not None
            )
            raise FlagRuleRefusal(rule, names, ctx=ctx)


def refused_with(path: str, flag: str) -> tuple[str, ...]:
    """The operands `flag` is exclusive with in `path`, in table order (for census tests)."""
    return tuple(
        rule.flags[1]
        for rule in FLAG_RULES
        if rule.kind == "exclusive" and rule.path == path and rule.flags[0] == flag
    )
