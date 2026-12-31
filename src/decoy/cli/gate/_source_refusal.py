"""The line for a source that a read refused: one rule for `validate` and every scan."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from decoy._safe_messages import failure_text
from decoy._safe_slots import name_slot, token_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def declared_columns_refused(code: str, source: str | None, summary: SafeText) -> SafeText:
    """`<code>: source <name> (<summary>)`, the line `decoy run` has always given for a source
    file the declared columns do not fit. The code is the engine's registry code, the name goes
    through the display rule, and the summary is the catalog's fixed text."""
    from decoy_engine.safe_output import SafeText

    def typed(text: object) -> SafeText:
        return cast("SafeText", text)

    if source is None:
        return typed(
            SafeText.literal_template(
                "{code}: {summary}", names={"code": token_slot(code)}, texts={"summary": summary}
            )
        )
    return typed(
        SafeText.literal_template(
            "{code}: source {name} ({summary})",
            names={"code": token_slot(code), "name": name_slot(source)},
            texts={"summary": summary},
        )
    )


def source_file_refusal(exc: BaseException, source: str | None = None) -> SafeText | None:
    """The line for a read that refused a source, else None: a `source_file.*` code, or a name in
    the file that holds a password.

    One rule for `validate` and every scan. `source` is the declared source to name, None for a
    scan: its table is named after the file that the user typed, which a refusal does not repeat."""
    from decoy_engine import PipelineValidationError, reasons

    if not isinstance(exc, PipelineValidationError):
        return None
    code = str(exc.code)
    if not code.startswith("source_file.") and code != str(reasons.config.NAME_HOLDS_PASSWORD):
        return None
    return declared_columns_refused(str(exc.code), source, failure_text(exc))
