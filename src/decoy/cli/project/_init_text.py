"""The fixed text of `decoy init` and `decoy run --all` refusals, as typed text.

Each sentence is written once here, from a literal. A file or pipeline name goes in through a
checked slot, and a flag comes from a closed table, so a refusal never holds a value the user
typed beyond a name or a path the display rules allow. Reason codes stay in `_init_errors`.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import (
    atomic_write_text,
    file_name_text,
    joined,
    label_of,
    name_text,
)
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def _path(path: str | Path) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("{where}", paths={"where": path_slot(path)}))


# --- the scan flags `decoy init` shares with `decoy scan` --------------------------------------


class ScanFlag(Enum):
    """A scan flag a user can give `decoy init`. The member value is the flag as typed."""

    HEADER = "--has-header/--no-header"
    COLUMN_NAMES = "--column-names"
    FORMAT = "--format"
    LAYOUT = "--layout"
    ROWS = "--rows"
    DETECTORS = "--detectors"
    NER_MODEL = "--ner-model"

    def text(self) -> SafeText:
        from decoy_engine.safe_output import SafeText

        words = {
            ScanFlag.HEADER: SafeText.const("--has-header/--no-header"),
            ScanFlag.COLUMN_NAMES: SafeText.const("--column-names"),
            ScanFlag.FORMAT: SafeText.const("--format"),
            ScanFlag.LAYOUT: SafeText.const("--layout"),
            ScanFlag.ROWS: SafeText.const("--rows"),
            ScanFlag.DETECTORS: SafeText.const("--detectors"),
            ScanFlag.NER_MODEL: SafeText.const("--ner-model"),
        }
        return _typed(words[self])


def flags_text(flags: Sequence[ScanFlag]) -> SafeText:
    return joined([flag.text() for flag in flags])


def flags_without_source(flags: Sequence[ScanFlag]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{flags} need a data file to scan; name one.", texts={"flags": flags_text(flags)}
        )
    )


# --- init refusals -----------------------------------------------------------------------------


def remote_source() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("decoy init reads local files only; cloud sources are not supported here.")
    )


def output_exists() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("The output file already exists."))


def output_exists_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("rerun with --yes to replace it."))


def output_is_input() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "The output file is one of the input files; init will not overwrite an input."
        )
    )


def output_symlink() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "The output file is a symbolic link; give the real path of the file to write."
        )
    )


def source_empty() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--source is empty; name a data file."))


def header_suspect() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "A file looks like it has no header row. For one file, run again with --no-header and "
            "--column-names A,B,... (one name per column)."
        )
    )


def snapshot_is_yaml() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("init FILE --preset generate writes YAML; name the -o file .yaml or .yml.")
    )


def output_kind() -> SafeText:
    """The suffixes are `decoy._config_file.PIPELINE_SUFFIXES`; a test pins the two together."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("-o must name a file that ends in .yaml, .yml, .decoy, or be - for stdout.")
    )


def output_kind_conflict() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--yaml writes YAML, but the -o file name ends in .decoy."))


def source_missing() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the source file does not exist."))


def source_given_twice() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Give the source file once: as the argument or with --source."))


def name_needed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Give the pipeline a name: decoy init <name>."))


def folder_unchecked() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("The pipeline folder could not be checked."))


def folder_not_made() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("The pipeline folder could not be made."))


def folder_linked(name: str) -> SafeText:
    """`name` is a pipeline name that already passed the name rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "pipelines/{name} is, or sits under, a link; init does not write through links.",
            texts={"name": name_text(name)},
        )
    )


def unsafe_name() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("A source, table or column name holds a control character."))


def starter_failed(exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the starter config failed: {label}.", texts={"label": label_of(exc)}
        )
    )


def starter_notes_mismatch() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the scan notes do not match the suggested lines."))


def notes_withheld(count: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{count} note(s) name a table or column that is not a plain word, "
            "so --json shows <withheld> for them.",
            counts={"count": count_slot(count)},
        )
    )


def columns_may_not_fit(count: int, total: int) -> SafeText:
    """The summary of the notes that say a masked column may not fit its old schema."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{count} of {total} columns may not fit the old column type, length or unique rule. "
            "The note beside each column says why.",
            counts={"count": count_slot(count), "total": count_slot(total)},
        )
    )


def scaffold_invalid(exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the scaffold failed PipelineConfig validation: {label}.",
            texts={"label": label_of(exc)},
        )
    )


def scaffold_not_written(exc: AtomicWriteError) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not write the scaffold: {reason}",
            texts={"reason": atomic_write_text(exc.code, exc.errno)},
        )
    )


# --- the `.decoy` scaffold writer (`ScaffoldError`) --------------------------------------------


def header_not_comments() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the scaffold header is not made of comment lines."))


def decoy_not_written(cause: BaseException) -> SafeText:
    """`cause` is a `lang` convert error: its class label is shown, never its text."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the .decoy scaffold could not be written: {label}", texts={"label": label_of(cause)}
        )
    )


def decoy_not_loaded() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the .decoy scaffold did not load."))


def decoy_wrong_marks() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the .decoy scaffold has the wrong number of review marks."))


# --- `decoy run` with no argument and `run --all` ----------------------------------------------


def no_pipelines() -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.const("No pipelines in the project.")
    hint = SafeText.const("Make one with `decoy init <name>`.")
    return _typed(message), _typed(hint)


def several_pipelines(names: Sequence[str]) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template(
        "The project has {count} pipelines: {names}.",
        texts={"names": joined([name_text(n) for n in names])},
        counts={"count": count_slot(len(names))},
    )
    hint = SafeText.const("name one, or run them all with `decoy run --all`.")
    return _typed(message), _typed(hint)


def pipelines_with_findings(found: int, total: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{found} of {total} pipelines have findings.",
            counts={"found": count_slot(found), "total": count_slot(total)},
        )
    )


def pipelines_failed(failed: int, total: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{failed} of {total} pipelines failed.",
            counts={"failed": count_slot(failed), "total": count_slot(total)},
        )
    )


def pipelines_stopped(not_run: int, total: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "stopped: {not_run} of {total} pipelines were not run.",
            counts={"not_run": count_slot(not_run), "total": count_slot(total)},
        )
    )


def unsupported_extension() -> SafeText:
    """Fixed wording: the suffix the user typed is not shown."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("unsupported file extension; expected .csv, .tsv, or .parquet"))


def unknown_preset() -> SafeText:
    """Fixed wording. A failed lookup establishes no trusted name, so the rejected word is not
    shown, whatever it looks like. A suggestion comes from `did_you_mean_preset`."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("unknown preset."))


def did_you_mean_preset(guess: str) -> SafeText:
    """`guess` is one of the bundled preset names."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("did you mean {guess}?", texts={"guess": name_text(guess)})
    )


def list_presets_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("list every preset with `decoy list templates`."))


def pick_preset_hint(names: Sequence[str]) -> SafeText:
    """`names` are the bundled preset names."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "pick one of: {names}.", texts={"names": joined([name_text(n) for n in names])}
        )
    )


def template_has_no_path(key: str) -> SafeText:
    """`key` is `sources` or `targets`, the two blocks a preset template fills in."""
    from decoy_engine.safe_output import SafeText

    if key == "sources":
        return _typed(SafeText.const("preset template has no path under sources:"))
    return _typed(SafeText.const("preset template has no path under targets:"))


def preset_columns_kept(why: str) -> SafeText:
    """Why a preset's own columns are written: `why` is `flag`, `suspect` or `unreadable`. No
    cell of the file is in it."""
    from decoy_engine.safe_output import SafeText

    if why == "suspect":
        return _typed(
            SafeText.const(
                "the columns are the preset's, not your file's: row 1 of the file looks like "
                "data, not column names."
            )
        )
    if why == "unreadable":
        return _typed(
            SafeText.const(
                "the columns are the preset's, not your file's: the file could not be read."
            )
        )
    return _typed(
        SafeText.const(
            "the columns are the preset's, not your file's: pass --has-header if row 1 of the "
            "file holds the column names."
        )
    )


def extra_source_ignored(path: Path, position: int) -> SafeText:
    """A file the preset does not use: by name where the display rule shows it, else by its
    position among the files given."""
    from decoy_engine.safe_output import SafeText

    shown = file_name_text(path)
    if shown is None:
        return _typed(
            SafeText.literal_template(
                "the preset writes one table: file {n} that you gave is not used.",
                counts={"n": count_slot(position)},
            )
        )
    return _typed(
        SafeText.literal_template(
            "the preset writes one table: {file} is not used.", texts={"file": shown}
        )
    )
