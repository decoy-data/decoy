"""Command-line usage rules: the flag pairs that cannot go together, in one table."""

from decoy.cli.usage._flag_rules import (
    FLAG_RULES,
    REASON_CODES,
    FlagRule,
    FlagRuleRefusal,
    NameOrFilesRefusal,
    OneFitFileRefusal,
    check_flag_rules,
    check_preset_reads_header,
    is_stdout_output,
    preserve_date_column,
    refused_with,
)
from decoy.cli.usage._header_flags import FitCommand
from decoy.cli.usage._stopped import report_stop

__all__ = [
    "FLAG_RULES",
    "REASON_CODES",
    "FitCommand",
    "FlagRule",
    "FlagRuleRefusal",
    "NameOrFilesRefusal",
    "OneFitFileRefusal",
    "check_flag_rules",
    "check_preset_reads_header",
    "is_stdout_output",
    "preserve_date_column",
    "refused_with",
    "report_stop",
]
