"""`decoy fmt` and `decoy convert`: the command surface of the Decoy language.

`decoy.__main__` registers both. This package is the only place in `decoy.cli` that reaches the
language package, and it does so inside the function bodies, so a run of any other command never
loads the compiler or `lark`.
"""

from decoy.cli.lang._convert import CONVERT_EPILOG, convert_command
from decoy.cli.lang._fmt import FMT_EPILOG, fmt_command
from decoy.cli.lang._keep import keep_note
from decoy.cli.lang._scaffold import decoy_scaffold

__all__ = [
    "CONVERT_EPILOG",
    "FMT_EPILOG",
    "convert_command",
    "decoy_scaffold",
    "fmt_command",
    "keep_note",
]
