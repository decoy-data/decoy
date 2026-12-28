"""One `post_scan.dismissed` entry as `.decoy` text, for `decoy validate` to print.

The converter writes it, so the text is what `decoy convert` gives for the same entry and is
checked to compile back to it. A second writer of language values here could drift from the
language.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

_HEAD, _TAIL = "scan after(dismissed: [", "])"
# The smallest pipeline that can hold the statement. The entry's own names stay out of it: a
# column without a rule can have a name that no rule can be written for.
_FILE = {"type": "file", "format": "csv", "path": "t.csv"}
_PIPELINE = {
    "version": 2,
    "global_settings": {},
    "sources": {"t": {**_FILE, "has_header": True}},
    "tables": [{"name": "t", "columns": [{"name": "c", "strategy": "passthrough"}]}],
    "targets": {"t": _FILE},
}


def dismissal_text(entry: Mapping[str, Any]) -> str:
    """`{table: people, column: ssn, ...}`, on one line with nothing a terminal would act on."""
    from decoy.lang import convert_config

    program = convert_config({**_PIPELINE, "post_scan": {"dismissed": [dict(entry)]}})
    (line,) = [row.strip() for row in program.split("\n") if row.strip().startswith(_HEAD)]
    text = line.removeprefix(_HEAD).removesuffix(_TAIL)
    # A name with such a character is always in double quotes, where a JSON escape reads back.
    return "".join(c if c.isprintable() else json.dumps(c)[1:-1] for c in text)
