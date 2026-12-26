"""`decoy fmt` and `decoy convert`: the command surface of the Decoy language, and the atomic
write of a text file they share with `decoy schema`; and the two evidence fingerprints of a
`.decoy` run, which hash the YAML `convert` writes.

`decoy.__main__` registers both. This package is the only place in `decoy.cli` that reaches the
language package, and it does so inside the function bodies, so a run of any other command never
loads the compiler or `lark`.
"""

from decoy.cli.lang._convert import (
    CONVERT_EPILOG,
    DecoyFingerprints,
    convert_command,
    decoy_fingerprints,
)
from decoy.cli.lang._fmt import FMT_EPILOG, fmt_command
from decoy.cli.lang._keep import keep_note
from decoy.cli.lang._scaffold import decoy_scaffold
from decoy.cli.lang._shared import publish_text

__all__ = [
    "CONVERT_EPILOG",
    "FMT_EPILOG",
    "DecoyFingerprints",
    "convert_command",
    "decoy_fingerprints",
    "decoy_scaffold",
    "fmt_command",
    "keep_note",
    "publish_text",
]
