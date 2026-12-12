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

from decoy._safe_messages import atomic_write_text, joined, label_of, name_text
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


def flags_with_preset(flags: Sequence[ScanFlag]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{flags} only apply when init scans data files; drop them or --preset.",
            texts={"flags": flags_text(flags)},
        )
    )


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


def stdout_with_json() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("-o - prints the pipeline on stdout, which --json also uses."))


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


def source_missing(path: str | Path) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("{file} does not exist.", texts={"file": _path(path)}))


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


def all_takes_no_name() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("--all runs every pipeline of the project, so it takes no pipeline name.")
    )


def _all_flag(flag: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    words = {
        "--evidence-out": SafeText.const("--evidence-out"),
        "--integrity-out": SafeText.const("--integrity-out"),
        "--vault": SafeText.const("--vault"),
        "--result": SafeText.const("--result"),
        "--out-dir": SafeText.const("--out-dir"),
        "--sample-root": SafeText.const("--sample-root"),
    }
    return _typed(words[flag]) if flag in words else name_text(flag)


def all_refuses_flags(flags: Sequence[str]) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template(
        "{flags} names one file, and --all would write it once per pipeline.",
        texts={"flags": joined([_all_flag(f) for f in flags])},
    )
    hint = SafeText.const("run the pipelines one at a time to use it.")
    return _typed(message), _typed(hint)


def no_pipelines(root: Path) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template("No pipelines in {root}.", texts={"root": _path(root)})
    hint = SafeText.const("Make one with `decoy init <name>`.")
    return _typed(message), _typed(hint)


def several_pipelines(root: Path, names: Sequence[str]) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template(
        "{root} has {count} pipelines: {names}.",
        texts={"root": _path(root), "names": joined([name_text(n) for n in names])},
        counts={"count": count_slot(len(names))},
    )
    hint = SafeText.const("name one, or run them all with `decoy run --all`.")
    return _typed(message), _typed(hint)


def pipelines_failed(failed: int, total: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{failed} of {total} pipelines failed.",
            counts={"failed": count_slot(failed), "total": count_slot(total)},
        )
    )


def already_exists(path: Path) -> tuple[SafeText, SafeText]:
    """`<file> already exists.` and the hint to rerun with `--yes`."""
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template("{file} already exists.", texts={"file": _path(path)})
    return _typed(message), _typed(SafeText.const("rerun with --yes to overwrite."))


def unsupported_extension(suffix: str) -> SafeText:
    """`suffix` is the file's own suffix, shown through the path rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "unsupported file extension {suffix}; expected .csv, .tsv, or .parquet",
            texts={"suffix": _path(suffix)},
        )
    )


def unknown_preset(preset: str) -> SafeText:
    """`preset` is the word the user typed, shown through the display rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("unknown preset {preset}.", texts={"preset": name_text(preset)})
    )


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
