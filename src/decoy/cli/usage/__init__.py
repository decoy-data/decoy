"""Command-line usage rules: the flag pairs that cannot go together, in one table."""

from decoy.cli.usage._flag_rules import (
    FLAG_RULES,
    REASON_CODES,
    RUN_REFUSAL_META,
    FlagRule,
    FlagRuleRefusal,
    NameOrFilesRefusal,
    check_flag_rules,
    handed_to_run,
    is_stdout_output,
    refused_with,
)

__all__ = [
    "FLAG_RULES",
    "REASON_CODES",
    "RUN_REFUSAL_META",
    "FlagRule",
    "FlagRuleRefusal",
    "NameOrFilesRefusal",
    "check_flag_rules",
    "handed_to_run",
    "is_stdout_output",
    "refused_with",
]
