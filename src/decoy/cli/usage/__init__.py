"""Command-line usage rules: the flag pairs that cannot go together, in one table."""

from decoy.cli.usage._flag_rules import (
    FLAG_RULES,
    OPERAND_COLUMNS,
    REASON_CODES,
    FlagRule,
    FlagRuleRefusal,
    NameOrFilesRefusal,
    check_flag_rules,
    date_flag_column,
    is_stdout_output,
    preserve_date_column,
    refused_with,
)

__all__ = [
    "FLAG_RULES",
    "OPERAND_COLUMNS",
    "REASON_CODES",
    "FlagRule",
    "FlagRuleRefusal",
    "NameOrFilesRefusal",
    "check_flag_rules",
    "date_flag_column",
    "is_stdout_output",
    "preserve_date_column",
    "refused_with",
]
