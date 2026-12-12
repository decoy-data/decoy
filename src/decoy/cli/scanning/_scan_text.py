"""The fixed text of a `decoy scan` usage refusal and of the scan command's own errors, as typed text.

Each sentence is written once here, from a literal. A file, a table or a flag word goes in through
a checked slot, so a refusal never holds a value the user typed beyond a name or a path the display
rules allow. The two spellings of a rule (`--column-names` for the CLI, `column_names` for
`decoy.scan()`) are two literal word sets and one template per rule, so the routes cannot drift.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, cast

from decoy._safe_messages import atomic_write_text, label_of, name_text, token_text
from decoy._safe_slots import path_slot
from decoy.safe_url import Locator

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


class _Words(NamedTuple):
    """The caller's own names for the scan inputs, as fixed text."""

    has_header: SafeText
    no_header: SafeText
    column_names: SafeText
    column_names_example: SafeText
    names_shape: SafeText
    layout: SafeText
    layout_hint: SafeText
    format: SafeText


def _words(api: bool) -> _Words:
    from decoy_engine.safe_output import SafeText

    if api:
        return _Words(
            has_header=_typed(SafeText.const("has_header=True")),
            no_header=_typed(SafeText.const("has_header=False")),
            column_names=_typed(SafeText.const("column_names")),
            column_names_example=_typed(SafeText.const("column_names=['a', 'b', 'c']")),
            names_shape=_typed(SafeText.const("a list")),
            layout=_typed(SafeText.const("layout=")),
            layout_hint=_typed(
                SafeText.const(
                    "pass layout= a layout file path, or a list of {name, start, width} columns"
                )
            ),
            format=_typed(SafeText.const("format")),
        )
    return _Words(
        has_header=_typed(SafeText.const("--has-header")),
        no_header=_typed(SafeText.const("--no-header")),
        column_names=_typed(SafeText.const("--column-names")),
        column_names_example=_typed(SafeText.const("--column-names a,b,c")),
        names_shape=_typed(SafeText.const("a comma-separated list")),
        layout=_typed(SafeText.const("--layout")),
        layout_hint=_typed(
            SafeText.const("provide a layout file: decoy scan FILE --layout layout.yaml")
        ),
        format=_typed(SafeText.const("--format")),
    )


def place_text(place: Locator) -> SafeText:
    """A file as the user may see it. A `Locator` that its own display rule changed (a URL, a
    credential) is a remote location and names no part of it; any other path goes through the
    path rule, which shows `<withheld>` for a spelling it refuses."""
    from decoy_engine.safe_output import SafeText

    if str(place) != place.raw:
        return _typed(SafeText.const("a remote location"))
    return _typed(SafeText.literal_template("{where}", paths={"where": path_slot(place.raw)}))


# --- scan usage errors (`ScanUsageError`) -----------------------------------------------------


def bad_strategy() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("strategy must be one of ['full', 'head', 'random']."))


def bad_rows() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("rows must be 0 or more."))


def dataframe_options() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "format, layout, has_header and column_names apply to a file path, not to a DataFrame."
        )
    )


def names_empty(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    return _typed(
        SafeText.literal_template(
            "{names} must be {shape} of non-empty names.",
            texts={"names": w.column_names, "shape": w.names_shape},
        )
    )


def names_repeat(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{names} must not repeat a name.", texts={"names": _words(api).column_names}
        )
    )


def names_need_no_header(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    return _typed(
        SafeText.literal_template(
            "{names} requires {no_header}.",
            texts={"names": w.column_names, "no_header": w.no_header},
        )
    )


def names_one_csv(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{names} applies to exactly one CSV file.", texts={"names": _words(api).column_names}
        )
    )


def header_unsaid(place: Locator, api: bool) -> tuple[SafeText, SafeText]:
    """(message, hint) for a CSV whose first row is not said to be a header or data."""
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    message = SafeText.literal_template(
        "{file}: say whether the first row is a header.", texts={"file": place_text(place)}
    )
    hint = SafeText.literal_template(
        "pass {has_header} (row 1 holds the column names) or {no_header} "
        "(row 1 is data; give the names with {example}).",
        texts={
            "has_header": w.has_header,
            "no_header": w.no_header,
            "example": w.column_names_example,
        },
    )
    return _typed(message), _typed(hint)


def no_header_needs_names(api: bool) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    message = SafeText.literal_template(
        "{no_header} needs {example} (one name per column).",
        texts={"no_header": w.no_header, "example": w.column_names_example},
    )
    return _typed(message), _typed(SafeText.const("a headerless file has no column names to read."))


def is_directory(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{file}: is a directory, not a file.", texts={"file": place_text(place)}
        )
    )


def file_not_found(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("{file}: file not found.", texts={"file": place_text(place)})
    )


def bad_format(api: bool) -> SafeText:
    """The `--format` word is a closed list; the operand the user typed is not echoed."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{format} must be one of ['delimited', 'fixed-width', 'parquet'].",
            texts={"format": _words(api).format},
        )
    )


def one_file_only(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    return _typed(
        SafeText.literal_template(
            "{format} and {layout} apply to exactly one file.",
            texts={"format": w.format, "layout": w.layout},
        )
    )


def table_collision(first: Locator, second: Locator, table: str) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.literal_template(
        "{first} and {second} both become the table {table}.",
        texts={
            "first": place_text(first),
            "second": place_text(second),
            "table": name_text(table),
        },
    )
    hint = SafeText.const("rename one file, or scan them in separate runs.")
    return _typed(message), _typed(hint)


def layout_required(api: bool) -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    message = SafeText.literal_template(
        "Fixed-width input requires {layout}: column boundaries are ambiguous "
        "without an explicit layout spec.",
        texts={"layout": w.layout},
    )
    return _typed(message), w.layout_hint


def layout_not_found(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Layout file not found: {file}", texts={"file": place_text(place)}
        )
    )


def layout_unparsable(place: Locator | None) -> SafeText:
    """`place` is the layout file, or `None` for a layout given as a list."""
    from decoy_engine.safe_output import SafeText

    if place is None:
        return _typed(
            SafeText.const(
                "Could not parse the layout list: it must be a mapping with a "
                "'columns' list, each column with a string 'name' and integer 'start' and 'width'."
            )
        )
    return _typed(
        SafeText.literal_template(
            "Could not parse layout file {name}: it must be a mapping with a "
            "'columns' list, each column with a string 'name' and integer 'start' and 'width'.",
            texts={"name": place_text(Locator(place.name))},
        )
    )


def stream_conflict(flag: str) -> tuple[SafeText, SafeText]:
    """`flag` is `json` or `quiet`, the two output modes that own stdout."""
    from decoy_engine.safe_output import SafeText

    if flag == "json":
        message = SafeText.const(
            "--output - (stream the scan to stdout) cannot be combined with --json: "
            "both own stdout."
        )
    else:
        message = SafeText.const(
            "--output - (stream the scan to stdout) cannot be combined with --quiet: "
            "both own stdout."
        )
    hint = SafeText.const("save to a file (--output scan.json), or drop the conflicting flag.")
    return _typed(message), _typed(hint)


def save_not_local() -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    return (
        _typed(SafeText.const("--save takes local files only.")),
        _typed(SafeText.const("scan a local file, or scan without --save.")),
    )


def save_needs_names() -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    message = SafeText.const(
        "--save needs declared column names for a delimited file: a saved scan never takes field "
        "names from a row of the file."
    )
    hint = SafeText.const(
        "add --no-header --column-names a,b,c (row 1 is then scanned as data). If the file has a "
        "header row, remove that row first, or scan without --save."
    )
    return _typed(message), _typed(hint)


def detail_off() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("--output-detail needs the library, and it is off or cannot be found here.")
    )


def detail_off_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("unset DECOY_LIBRARY=off, or pass --library DIR."))


def detail_failed(code: str | None) -> SafeText:
    """The scratch folder could not be taken; `code` is the library's reason code, if any."""
    from decoy_engine.safe_output import SafeText

    if code is None:
        return _typed(SafeText.const("--output-detail could not prepare its scratch folder"))
    return _typed(
        SafeText.literal_template(
            "--output-detail could not prepare its scratch folder ({code}).",
            texts={"code": token_text(code)},
        )
    )


def detail_not_written() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the scan detail file could not be written."))


# --- `--detectors` and `--ner-model` ----------------------------------------------------------


def detectors_bad_list() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("--detectors takes classifier and ner, each once; regex always runs.")
    )


def detectors_bad_model() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--ner-model must be a plain package name."))


def detectors_needs_ner() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--ner-model needs ner in --detectors."))


# --- the scan command's own errors ------------------------------------------------------------


def output_is_input() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "The output file is one of the input files; scan will not overwrite an input."
        )
    )


def scan_failed_atomic(exc: AtomicWriteError) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "scan failed: {reason}", texts={"reason": atomic_write_text(exc.code, exc.errno)}
        )
    )


def scan_failed_table(table: str, cause_class: str) -> SafeText:
    """`cause_class` is the class name the engine reports for the failing read."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "scan failed: table {table}: {cause}",
            texts={"table": name_text(table), "cause": name_text(cause_class)},
        )
    )


def scan_failed(exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("scan failed: {label}", texts={"label": label_of(exc)}))


def model_cannot_run(source: str, model_id: str) -> SafeText:
    """`the <source> model <id> cannot run here.` Both words are the engine's closed ids."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the {source} model {model} cannot run here.",
            texts={"source": name_text(source), "model": name_text(model_id)},
        )
    )


# --- `decoy scan fields|show|diff` ------------------------------------------------------------


def looks_like_raw_data(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{name} looks like raw data, not a saved scan JSON.",
            texts={"name": place_text(Locator(place.name))},
        )
    )


def scan_it_first(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "scan it first: decoy scan {file} --has-header --output scan.json",
            texts={"file": place_text(place)},
        )
    )


def pass_scan_json() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("pass the JSON file produced by decoy scan --output scan.json"))


def load_not_found(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not open {file}: file not found.", texts={"file": place_text(place)}
        )
    )


def load_bad_json(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not parse {file} as JSON.", texts={"file": place_text(place)}
        )
    )


def load_failed(place: Locator, exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not load {file} ({label}).",
            texts={"file": place_text(place), "label": label_of(exc)},
        )
    )


def remote_not_local(code: str) -> SafeText:
    """The refusal of a URL where `decoy scan` takes a local file; `code` names which input."""
    from decoy_engine.safe_output import SafeText

    if code == "scan.remote_source":
        return _typed(
            SafeText.const(
                "The source must be a local file; cloud locations are not supported here."
            )
        )
    if code == "scan.remote_layout":
        return _typed(
            SafeText.const(
                "The layout must be a local file; cloud locations are not supported here."
            )
        )
    if code == "scan.remote_output":
        return _typed(
            SafeText.const(
                "The output must be a local file; cloud locations are not supported here."
            )
        )
    return _typed(
        SafeText.const("The library must be a local file; cloud locations are not supported here.")
    )


def field_not_in_scan(field: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("Field {field} not in scan.", texts={"field": name_text(field)})
    )


def did_you_mean(name: str) -> SafeText:
    """`name` is a column name from the saved scan, so it goes through the display rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("did you mean {name}", texts={"name": name_text(name)}))


def list_fields(place: Locator) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "list all fields with decoy scan fields {file}", texts={"file": place_text(place)}
        )
    )


def diff_arguments() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("give OLD and NEW, or --latest alone."))


def diff_arguments_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("decoy scan diff OLD NEW, or decoy scan diff --latest"))


def diff_one_stdin() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("only one of OLD or NEW can be `-` (stdin)."))


def diff_one_stdin_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("pipe one scan, pass the other as a path."))
