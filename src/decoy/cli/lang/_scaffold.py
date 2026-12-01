"""The `.decoy` text of a scan scaffold: the header, the converter's program, and its own check.

`decoy init` calls `decoy_scaffold` once, and it is the only init caller of the converter. The
text is never built from the scan directly and no YAML is loaded here. Before anything is
written the full text, header included, goes through the one loader, and the number of `?`
marks it finds must equal the number of statements that carry a review note. That proves the
header cannot add, hide or break a statement.

The language package is reached inside the function body, so a run of any other command never
loads the compiler or `lark`. `decoy init` hands this function to `build_scaffold`, so the scan
code in `cli/project` does not import this package (and `decoy run` never reaches it).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from decoy._config_file import ConfigFileError, load_pipeline
from decoy.cli.project import ScaffoldError

# Only the suffix selects the `.decoy` reader. The text is passed in, so no file is read.
_NAME = Path("scaffold.decoy")


def expected_marks(config: Mapping[str, Any], review: Mapping[tuple[str, str], str]) -> int:
    """How many `?` marks the review keys call for.

    One for each reviewed plain column, and one for each coherent group that holds a reviewed
    column (the grammar puts a mark on `mask`, `keep` and group statements, never on a link). A
    table note `(table, "")` makes no mark.
    """
    count = 0
    for table in config["tables"]:
        reviewed = {column for owner, column in review if owner == table["name"] and column}
        grouped: set[str] = set()
        for column in table.get("columns", []):
            if column["name"] in grouped:
                continue
            if column.get("coherent_with"):
                members = [column["name"], *column["coherent_with"]]
                grouped.update(members)
                count += any(member in reviewed for member in members)
            else:
                count += column["name"] in reviewed
    return count


def decoy_scaffold(
    config: Mapping[str, Any],
    review: Mapping[tuple[str, str], str],
    *,
    header: Sequence[str],
) -> str:
    """The header comment lines, then the converter's program for `config` with `review` marks.

    Every `header` line must be one comment line; the caller encodes names with `comment_text`.
    Raises `ScaffoldError`.
    """
    from decoy.lang import ConvertError, convert_config

    if not all(line.startswith("#") and line.isprintable() for line in header):
        raise ScaffoldError("the scaffold header is not made of comment lines.", internal=True)
    refusal: ConvertError | None = None
    program = ""
    try:
        program = convert_config(dict(config), review=review)
    except ConvertError as exc:
        refusal = exc
    if refusal is not None:
        raise ScaffoldError(
            f"the .decoy scaffold could not be written: {refusal.message}", internal=True
        )
    text = "".join(f"{line}\n" for line in header) + program
    _check(text, expected_marks(config, review))
    return text


def _check(text: str, expected: int) -> None:
    failed: str | None = None
    try:
        found = len(load_pipeline(_NAME, text=text).unreviewed)
    except ConfigFileError:
        failed = "the .decoy scaffold did not load."
    else:
        if found != expected:
            failed = "the .decoy scaffold has the wrong number of review marks."
    if failed is not None:
        raise ScaffoldError(failed, internal=True)


__all__ = ["decoy_scaffold", "expected_marks"]
