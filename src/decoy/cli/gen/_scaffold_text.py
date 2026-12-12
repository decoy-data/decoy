"""The fixed text of a `decoy init <csv> --preset generate` refusal, as typed text.

Each sentence is written once here, from a literal. A file goes in through the path rule and a
column or table name through the display rule, so a refusal never holds a cell value or a
spelling those rules refuse.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import atomic_write_text, joined, loc_text, token_text
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import SafeText
    from decoy.cli.gate import GateFinding


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def _path(path: str | Path) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("{where}", paths={"where": path_slot(path)}))


def to_stdout() -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.const(
        "init <csv> --preset generate writes a snapshot file beside the config, so the "
        "config cannot go to stdout."
    )
    hint = SafeText.const("choose a file with -o, for example -o pipeline.yaml.")
    return _typed(message), _typed(hint)


def control_character(*, csv: bool) -> tuple[SafeText, SafeText]:
    """`csv` picks which path held the character: the CSV or the output."""
    from decoy_engine.safe_output import SafeText

    if csv:
        message = SafeText.const("the CSV path contains a control character, such as a line break.")
    else:
        message = SafeText.const(
            "the output path contains a control character, such as a line break."
        )
    hint = SafeText.const("rename the file or choose another path.")
    return _typed(message), _typed(hint)


def already_exists(path: Path) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template("{file} already exists.", texts={"file": _path(path)})
    return _typed(message), _typed(SafeText.const("rerun with --yes to overwrite."))


def finding_text(finding: GateFinding) -> SafeText:
    """One gate finding: its typed message when it has one, else its reason code; then its
    location as the display rule shows it."""
    from decoy_engine.safe_output import SafeText

    typed = finding.message
    body = typed if type(typed) is SafeText else token_text(finding.code)
    if finding.location is None:
        return _typed(body)
    return _typed(
        SafeText.literal_template(
            "{body} (at {where})", texts={"body": body, "where": loc_text(finding.location)}
        )
    )


def does_not_validate(findings: Sequence[SafeText], shown: int) -> tuple[SafeText, SafeText]:
    """The first `shown` findings, then how many more there are."""
    from decoy_engine.safe_output import SafeText

    first = _joined_semicolon(findings[:shown])
    more = len(findings) - shown
    if more > 0:
        message = SafeText.literal_template(
            "the generated config does not validate: {findings} (and {more} more)",
            texts={"findings": first},
            counts={"more": count_slot(more)},
        )
    else:
        message = SafeText.literal_template(
            "the generated config does not validate: {findings}", texts={"findings": first}
        )
    hint = SafeText.const(
        "replace the column with a generator type (decoy explain generation) or remove it."
    )
    return _typed(message), _typed(hint)


def _joined_semicolon(parts: Sequence[SafeText]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for part in parts:
        out = (
            part
            if out is None
            else _typed(
                SafeText.literal_template("{head}; {tail}", texts={"head": out, "tail": part})
            )
        )
    return out if out is not None else _typed(SafeText.const(""))


def not_confirmed(exc: AtomicWriteError, config: Path, snapshot: Path) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template(
        "the scaffold files were written, but the disk did not confirm them ({reason}).",
        texts={"reason": atomic_write_text(exc.code, exc.errno)},
    )
    hint = SafeText.literal_template(
        "check {config} and {snapshot} before you use them.",
        texts={"config": _path(config), "snapshot": _path(snapshot)},
    )
    return _typed(message), _typed(hint)


def rollback_incomplete(
    kept: Sequence[str], left: Sequence[str], folder: Path
) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = _typed(SafeText.const("could not write the scaffold and could not undo every file."))
    if kept:
        message = _typed(
            SafeText.literal_template(
                "{head} The old file is kept at {names} in {folder}.",
                texts={
                    "head": message,
                    "names": joined([_path(n) for n in kept]),
                    "folder": _path(folder),
                },
            )
        )
    if left:
        message = _typed(
            SafeText.literal_template(
                "{head} A new file could not be removed: {names}.",
                texts={"head": message, "names": joined([_path(n) for n in left])},
            )
        )
    hint = SafeText.const(
        "rename a kept file back over the one it replaced; delete a left-over new file."
    )
    return message, _typed(hint)


def not_written(exc: AtomicWriteError | None) -> SafeText:
    """`exc` is the atomic failure, or `None` for any other write error."""
    from decoy_engine.safe_output import SafeText

    if exc is None:
        return _typed(
            SafeText.const("could not write the scaffold: write failed. Nothing was changed.")
        )
    return _typed(
        SafeText.literal_template(
            "could not write the scaffold: {reason}. Nothing was changed.",
            texts={"reason": atomic_write_text(exc.code, exc.errno)},
        )
    )
