"""The text a command shows for an engine plan or subset refusal.

The engine's own message can quote a config value, so it is never shown. The text is built from
parts that hold no value: the catalog summary (`render_failure`), the names in the error's `path`
(table, column and option, as name slots) and, for a few codes, a fix the CLI writes itself.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import name_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

# The path the engine gives a generate-column refusal: tables.<table>.generate_columns.<column>[.<option>]
_GENERATE_PATH = re.compile(r"tables\.([^.]+)\.generate_columns\.([^.]+)(?:\.(.+))?")


def plan_error_text(exc: Exception) -> SafeText:
    """The summary of `exc`, then where it is (names from `path`), then the fix for its code."""
    from decoy_engine.safe_output import SafeText, render_failure

    text = render_failure(exc)
    for part in (_where(getattr(exc, "path", None)), _fix(getattr(exc, "code", None))):
        if part is not None:
            text = cast(
                "SafeText",
                SafeText.literal_template("{head}{part}", texts={"head": text, "part": part}),
            )
    return text


def _where(path: object) -> SafeText | None:
    """` At table 'T', column 'C'[, option 'O'].` for a generate-column path, else nothing."""
    from decoy_engine.safe_output import SafeText

    found = _GENERATE_PATH.fullmatch(path) if isinstance(path, str) else None
    if found is None:
        return None
    table, column, option = (name_slot(part) if part else None for part in found.groups())
    if option is None:
        return cast(
            "SafeText",
            SafeText.literal_template(
                " At table '{table}', column '{column}'.",
                names={"table": table, "column": column},
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            " At table '{table}', column '{column}', option '{option}'.",
            names={"table": table, "column": column, "option": option},
        ),
    )


def _fix(code: object) -> SafeText | None:
    """The CLI's own next step for the codes whose engine message used to carry it."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    if code == reasons.config.SUBSET_DANGLING_NOT_ACKNOWLEDGED:
        return cast(
            "SafeText",
            SafeText.const(
                " Add `allow dangling` to the subset block (YAML: `allow_dangling: true`) to "
                "accept orphaned child rows, or set the edge direction to 'both' or 'upward'."
            ),
        )
    if code == reasons.plan.DATE_SHIFT_REQUIRES_DATE_FORMAT:
        return cast(
            "SafeText",
            SafeText.const(" Set provider_config.date_format on the date_shift column."),
        )
    if code == reasons.plan.STATISTICAL_SNAPSHOT_UNREADABLE:
        return cast(
            "SafeText",
            SafeText.const(
                " snapshot_file could not be read. A relative path and a relative column_names "
                "file resolve against the config file's folder, not the working directory."
            ),
        )
    return None
