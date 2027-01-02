"""The fixed text of a `decoy scan` usage refusal and of the scan command's own errors, as typed text.

Each sentence is written once here, from a literal. A file, a table or a flag word goes in through
a checked slot, so a refusal never holds a value the user typed beyond a name or a path the display
rules allow. The two spellings of a rule (`--column-names` for the CLI, `column_names` for
`decoy.scan()`) are two literal word sets and one template per rule, so the routes cannot drift.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, cast

from decoy._safe_messages import atomic_write_text, label_of, name_text, token_text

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


def names_hold_credentials(api: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{names} must not hold a URL with credentials. The name is not shown.",
            texts={"names": _words(api).column_names},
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


def header_unsaid(api: bool) -> tuple[SafeText, SafeText]:
    """(message, hint) for a CSV whose first row is not said to be a header or data."""
    from decoy_engine.safe_output import SafeText

    w = _words(api)
    message = SafeText.const("the source file: say whether the first row is a header.")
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


def fit_header_unsaid() -> tuple[SafeText, SafeText]:
    """`header_unsaid` for a fit, which has one answer: it takes no `--column-names`."""
    from decoy_engine.safe_output import SafeText

    w = _words(api=False)
    hint = SafeText.literal_template(
        "pass {has_header} (row 1 holds the column names). fit needs column names: if the file "
        "has none, add a header row first.",
        texts={"has_header": w.has_header},
    )
    return header_unsaid(api=False)[0], _typed(hint)


def fit_needs_header() -> tuple[SafeText, SafeText]:
    from decoy_engine.safe_output import SafeText

    w = _words(api=False)
    message = SafeText.literal_template(
        "{no_header} is refused: fit needs column names.", texts={"no_header": w.no_header}
    )
    hint = SafeText.literal_template(
        "add a header row to the file, then pass {has_header}.", texts={"has_header": w.has_header}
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


def is_directory() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the source file: is a directory, not a file."))


def file_not_found() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the source file: file not found."))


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


def table_collision() -> tuple[SafeText, SafeText]:
    """Two source files give one table name. The name comes from a file name, so it is not shown."""
    from decoy_engine.safe_output import SafeText

    message = SafeText.const("two source files both become the same table.")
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


def layout_not_found() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Layout file not found."))


def layout_unparsable(has_file: bool) -> SafeText:
    """`has_file` is True for a layout file, False for a layout given as a list."""
    from decoy_engine.safe_output import SafeText

    if not has_file:
        return _typed(
            SafeText.const(
                "Could not parse the layout list: it must be a mapping with a "
                "'columns' list, each column with a string 'name' and integer 'start' and 'width'."
            )
        )
    return _typed(
        SafeText.const(
            "Could not parse the layout file: it must be a mapping with a "
            "'columns' list, each column with a string 'name' and integer 'start' and 'width'. "
            "An 'exact_record_width', if given, is true, false or left empty."
        )
    )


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


def scan_failed_table(cause_class: str) -> SafeText:
    """A source that would not read, by its role. `cause_class` is the class name the engine
    reports for the failing read.

    The table name is left out: for a positional file it is made from the file name the user
    typed (`1marker.parquet` becomes `t_1marker`), so no comparison with the operand can be
    trusted to catch it."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "scan failed: a source file could not be read ({cause})",
            texts={"cause": name_text(cause_class)},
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


def looks_like_raw_data() -> SafeText:
    """Fixed wording: the typed locator is never shown, only its role."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the scan file looks like raw data, not a saved scan JSON."))


def scan_it_first() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("scan it first: decoy scan SOURCE --has-header --output scan.json")
    )


def pass_scan_json() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("pass the JSON file produced by decoy scan --output scan.json"))


def load_not_found() -> SafeText:
    """The refusal of a scan that is not there. It names no file: a missing operand is never
    shown, since it may be a connection string or a bare token."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("could not open the scan: file not found."))


def load_bad_json() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("could not parse the scan file as JSON."))


def load_failed(exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not load the scan file ({label}).", texts={"label": label_of(exc)}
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


def field_not_in_scan() -> SafeText:
    """Fixed wording. The rejected word is not a name the scan knows, so it is never shown."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Field not in scan."))


def did_you_mean(name: str) -> SafeText:
    """`name` is a column name from the saved scan, so it goes through the display rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("did you mean {name}", texts={"name": name_text(name)}))


def list_fields() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("list all fields with decoy scan fields SCAN"))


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
