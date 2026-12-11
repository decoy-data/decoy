"""`decoy scan SOURCES...`: resolve the files, scan them through the engine, report.

`scan.py` declares the options and calls `run_scan`; everything between the arguments and the
terminal lives here so `scan.py` does not grow.

Every positional file becomes an explicit source descriptor (a CSV states `has_header`, a
headerless one supplies its column names) and goes to the engine's `scan_sources`. Nothing is
inferred about a header. What reaches the terminal, `--json` and `--output` is built from
`scan_set_to_dict(detail=False)`, the value-free `ScanSetCore`, plus counts from the in-memory
scan. The richer per-table detail, which can hold cell values, is never requested here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer

from decoy._atomic import AtomicWriteError, WriteMode, describe, write_local_target
from decoy.cli._sources import (
    csv_file_source,
    scan_gate_refusals,
    scan_prepared_sources,
    scan_refusal_fields,
)
from decoy.cli.exit_codes import EXIT_RUNTIME, EXIT_USAGE
from decoy.cli.io import OutputKind, Phrase, RunOutput, resolved_output_collisions
from decoy.cli.scanning import _detectors
from decoy.cli.scanning._engine_call import (
    ScanUsageError,
    check_scan_options,
    core_bytes,
    scan_descriptors,
)
from decoy.cli.scanning._layout import _check_layout_columns, _parse_layout
from decoy.cli.scanning._save import ScanSaveRequest
from decoy.safe_url import Locator
from decoy.ui.card import render_card
from decoy.ui.output import (
    OutputMode,
    OutputState,
    detector_log,
    emit_error,
    emit_json,
    emit_json_document,
)
from decoy.ui.scan_progress import scan_multistage
from decoy.ui.table import make_table
from decoy.ui.theme import accent, code, hint, warn

PII_NOTE = (
    "PII candidates are SUGGESTIONS based on pattern matching. "
    "They are not authoritative classifications. Review each flagged field "
    "and decide what masking to apply. Decoy never auto-classifies PII."
)

_FIXED_WIDTH_EXTENSIONS = frozenset({".fwf", ".dat", ".fixed", ".fw"})
_PARQUET_EXTENSIONS = frozenset({".parquet", ".pq"})
_FORMAT_FLAG = {"delimited": "csv", "parquet": "parquet", "fixed-width": "fixed_width"}

# Fixed text per warning identity. The engine warnings name a table, never a cell.
_WARNING_TEXT = {
    "scan_header_suspect": (
        "the first row looks like data, not column names; check --has-header / --no-header"
    ),
    "scan_key_type_mismatch": "the declared key columns differ in type",
}


def table_name_from_path(path: Path) -> str:
    """The table name a positional file gets: `[a-z0-9_]`, a `t_` prefix before a digit.

    One rule for one input (positional paths). The engine walk helper keeps connector labels
    verbatim and is a different rule for a different input.
    """
    name = re.sub(r"[^a-z0-9_]", "_", path.stem.lower())
    if not name or name[0].isdigit():
        name = "t_" + name
    return name


def safe_field_record(field: Mapping[str, Any]) -> dict[str, Any]:
    """The one renderer of a field for the card, `--show-fields` and `--json` (H5).

    Takes a `FieldCore` dict and keeps counts, rates, the type label and detector ids. The core
    has no member that can hold a cell value, so none can be copied through here.
    """
    return {
        "name": field["name"],
        "dtype": field["dtype"],
        "null_rate": field["null_rate"],
        "distinct_count": field["distinct_count"],
        "pii_score": field["pii_score"],
        "pii_candidate": field["pii_candidate"],
        "detector_hits": list(field["detector_hits"]),
        "model_hits": [_model_hit_record(h) for h in field.get("model_hits") or ()],
    }


def _model_hit_record(hit: Mapping[str, Any]) -> dict[str, Any]:
    """One `ModelHitCore` dict as the saved core writes it: ids, a band or a rate bucket."""
    model = hit["model"]
    return {
        "source": hit["source"],
        "detector_id": hit["detector_id"],
        "model": {"id": model["id"], "version": model["version"]},
        "band": hit["band"],
        "rate_bucket": hit["rate_bucket"],
    }


def model_hit_counts(fields: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Fields with at least one model hit (`fields`), and per source (`classifier`, `ner`)."""
    counts = {"fields": 0, "classifier": 0, "ner": 0}
    for f in fields:
        sources = {h["source"] for h in f["model_hits"]}
        counts["fields"] += bool(sources)
        for source in sources:
            counts[source] += 1
    return counts


def evidence_lines(field: Mapping[str, Any]) -> list[str]:
    """One line per hit, regex first: the detector ids, then each model's id, version and label."""
    lines = [f"regex: {d}" for d in field["detector_hits"]]
    for h in field["model_hits"]:
        model = f"{h['source']} {h['model']['id']} {h['model']['version']}"
        label = f"band {h['band']}" if h["band"] is not None else f"rate {h['rate_bucket']}"
        lines.append(f"{model}: {h['detector_id']} ({label})")
    return lines


def is_sample(table: Mapping[str, Any]) -> bool:
    """True unless the read reached the end of the source. An unknown basis reads as a sample,
    as the engine read model does."""
    return table.get("basis") != "whole"


def rows_scanned_text(table: Mapping[str, Any]) -> str:
    """The one rows label: `10,000 of about 28,058 (sample, head)` or `4,812 (whole file)`."""
    scanned = table["scanned_rows"]
    if not is_sample(table):
        return f"{scanned:,} (whole file)"
    total = table["row_count"]
    about = "" if table["row_count_exact"] else "about "
    return f"{scanned:,} of {about}{total:,} (sample, {table['sample_strategy']})"


def key_candidates_text(table: Mapping[str, Any]) -> str:
    """A claimed key needs counts over every row, so a sampled scan lists none."""
    if is_sample(table):
        return "not checked (sampled scan; --rows 0 reads every row)"
    return ", ".join(table["key_candidates"]) or "none"


def scanned_rows_note(table: Mapping[str, Any]) -> str | None:
    """The suffix a sampled saved scan puts on a count: "in 10,000 scanned rows".

    None for a whole read. A saved scan written before the basis labels has no `scanned_rows`
    (the read model fills `basis` with `sample`, so only that member tells it apart): it says
    so instead of naming a row count it never recorded.
    """
    if not is_sample(table):
        return None
    scanned = table.get("scanned_rows")
    if scanned is None:
        return "basis not recorded; read as a sample"
    return f"in {scanned:,} scanned rows"


def saved_field_facts(field: Mapping[str, Any], table: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The Type, Nulls and Distinct rows of `decoy scan show`, labelled with the table's basis."""
    note = scanned_rows_note(table)
    facts: list[tuple[str, str]] = []
    for key, label in (("dtype", "Type"), ("null_count", "Nulls"), ("distinct_count", "Distinct")):
        value = field.get(key)
        if value is None:
            continue
        counted = key != "dtype" and note is not None
        facts.append((label, f"{value} ({note})" if counted else str(value)))
    return facts


# ---------------------------------------------------------------------------
# Argument resolution (no file is read here)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScanSpelling:
    """How usage errors name the caller's own inputs: flags for the CLI, keywords for the API.

    One message template per rule, so the two routes cannot drift apart; only these names differ.
    """

    has_header: str
    no_header: str
    column_names: str
    column_names_example: str
    names_shape: str
    layout: str
    layout_hint: str
    format: str


CLI_SPELLING = ScanSpelling(
    has_header="--has-header",
    no_header="--no-header",
    column_names="--column-names",
    column_names_example="--column-names a,b,c",
    names_shape="a comma-separated list",
    layout="--layout",
    layout_hint="provide a layout file: decoy scan FILE --layout layout.yaml",
    format="--format",
)
API_SPELLING = ScanSpelling(
    has_header="has_header=True",
    no_header="has_header=False",
    column_names="column_names",
    column_names_example="column_names=['a', 'b', 'c']",
    names_shape="a list",
    layout="layout=",
    layout_hint="pass layout= a layout file path, or a list of {name, start, width} columns",
    format="format",
)


def _kind(loc: Locator, fmt: str | None) -> str:
    if fmt is not None:
        return _FORMAT_FLAG[fmt]
    suffix = loc.path.suffix.lower()
    if suffix in _PARQUET_EXTENSIONS:
        return "parquet"
    if suffix in _FIXED_WIDTH_EXTENSIONS:
        return "fixed_width"
    return "csv"


def is_fixed_width_path(path: Path) -> bool:
    """True when the suffix alone marks the file fixed-width (`--format` is not needed)."""
    return path.suffix.lower() in _FIXED_WIDTH_EXTENSIONS


def _split_names(raw: str | Sequence[str], spelling: ScanSpelling) -> list[str]:
    names = [n.strip() for n in (raw.split(",") if isinstance(raw, str) else raw)]
    if any(not n for n in names):
        raise ScanUsageError(
            f"{spelling.column_names} must be {spelling.names_shape} of non-empty names."
        )
    if len(set(names)) != len(names):
        raise ScanUsageError(f"{spelling.column_names} must not repeat a name.")
    return names


def _check_header_flags(
    paths: Sequence[Locator],
    kinds: Sequence[str],
    has_header: bool | None,
    names: list[str] | None,
    spelling: ScanSpelling,
) -> None:
    csv_files = [p for p, k in zip(paths, kinds, strict=True) if k == "csv"]
    if names is not None:
        if has_header is not False:
            raise ScanUsageError(f"{spelling.column_names} requires {spelling.no_header}.")
        if len(paths) != 1 or len(csv_files) != 1:
            raise ScanUsageError(f"{spelling.column_names} applies to exactly one CSV file.")
    if csv_files and has_header is None:
        raise ScanUsageError(
            f"{csv_files[0]}: say whether the first row is a header.",
            f"pass {spelling.has_header} (row 1 holds the column names) or {spelling.no_header} "
            f"(row 1 is data; give the names with {spelling.column_names_example}).",
        )
    if csv_files and has_header is False and names is None:
        raise ScanUsageError(
            f"{spelling.no_header} needs {spelling.column_names_example} (one name per column).",
            "a headerless file has no column names to read.",
        )


def _check_files(paths: Sequence[Locator]) -> None:
    for p in paths:
        if p.path.is_dir():
            raise ScanUsageError(f"{p}: is a directory, not a file.")
        if not p.path.exists():
            raise ScanUsageError(f"{p}: file not found.")


def resolve_sources(
    paths: Sequence[Path],
    *,
    fmt: str | None,
    layout: Path | list[dict] | None,
    has_header: bool | None,
    column_names: str | Sequence[str] | None,
    spelling: ScanSpelling = CLI_SPELLING,
) -> tuple[dict[str, dict[str, Any]], dict[str, Locator]]:
    """Positional files to `(name -> source descriptor, name -> locator as given)`, in order.

    The one place that checks input rules, for `decoy scan` and for `decoy.scan()`.
    """
    if fmt is not None and fmt not in _FORMAT_FLAG:
        raise ScanUsageError(
            f"{spelling.format} must be one of {sorted(_FORMAT_FLAG)}, got {fmt!r}."
        )
    locs = [Locator(str(p)) for p in paths]
    place = Locator(str(layout)) if isinstance(layout, Path) else layout
    _check_files(locs)
    if len(locs) > 1 and (fmt is not None or place is not None):
        raise ScanUsageError(f"{spelling.format} and {spelling.layout} apply to exactly one file.")
    shown: dict[str, Locator] = {}
    for p in locs:
        name = table_name_from_path(p.path)
        if name in shown:
            raise ScanUsageError(
                f"{shown[name]} and {p} both become the table {name!r}.",
                "rename one file, or scan them in separate runs.",
            )
        shown[name] = p
    kinds = [_kind(p, fmt) for p in locs]
    names = _split_names(column_names, spelling) if column_names is not None else None
    _check_header_flags(locs, kinds, has_header, names, spelling)
    layout_columns = _layout_columns(place, spelling) if "fixed_width" in kinds else None
    sources: dict[str, dict[str, Any]] = {}
    for name, p, kind in zip(shown, locs, kinds, strict=True):
        absolute = p.path.resolve()
        if kind == "parquet":
            sources[name] = {"type": "file", "format": "parquet", "path": str(absolute)}
        elif kind == "fixed_width":
            sources[name] = {
                "type": "file",
                "format": "fixed_width",
                "path": str(absolute),
                "layout": {"columns": layout_columns},
            }
        else:
            dialect: dict[str, Any] = {"has_header": bool(has_header)}
            if names is not None:
                dialect["column_names"] = names
            if p.path.suffix.lower() == ".tsv":
                dialect["delimiter"] = "\t"
            sources[name] = csv_file_source(absolute, **dialect)
    return sources, shown


def _layout_columns(layout: Locator | list[dict] | None, spelling: ScanSpelling) -> list[dict]:
    if layout is None:
        raise ScanUsageError(
            f"Fixed-width input requires {spelling.layout}: column boundaries are ambiguous "
            "without an explicit layout spec.",
            spelling.layout_hint,
        )
    if isinstance(layout, Locator) and not layout.path.exists():
        raise ScanUsageError(f"Layout file not found: {layout}")
    what = f"layout file {layout.name}" if isinstance(layout, Locator) else "the layout list"
    columns: list[dict] | None = None
    try:
        if isinstance(layout, Locator):
            columns = _parse_layout(layout.path)
        else:
            columns = _check_layout_columns(layout)
    except Exception:
        columns = None
    # Raised outside the handler with fixed text: the parser's message quotes the rejected
    # layout literal, and the error must not chain to it.
    if columns is None:
        raise ScanUsageError(
            f"Could not parse {what}: it must be a mapping with a "
            "'columns' list, each column with a string 'name' and integer 'start' and 'width'."
        )
    return columns


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _emit_error(
    state: OutputState,
    where: dict[str, Any],
    message: str,
    hint_text: str | None,
    code: str | None = None,
) -> None:
    emit_error(state, "scan", message, code=code, hint=hint_text, context=where)


def _failure_message(exc: Exception) -> str:
    """The class (and the table, when the engine names one), never the exception text."""
    from decoy_engine.profiling import ScanSourceError

    if isinstance(exc, AtomicWriteError):
        return f"scan failed: {describe(exc)}"
    if isinstance(exc, ScanSourceError):
        return f"scan failed: table {exc.table!r}: {exc.cause_class}"
    return f"scan failed: {type(exc).__name__}"


def scan_failure(exc: Exception) -> tuple[str, str | None]:
    """The value-free message and reason code of a failed scan, for any command that scans."""
    return _failure_message(exc), _failure_code(exc)


def _failure_code(exc: Exception) -> str | None:
    """The engine's reason code for the failure (`scan_source_failed` for a table that would not
    read, `unexpected_error` for an unclassified one). The adapter never reads the message."""
    # The one place that asks the engine for a reason is `_failure_reason`; the classifier is
    # total there, so an unclassified error maps to `unexpected_error`.
    from decoy.cli.run._errors import _failure_reason

    record = _failure_reason(exc, exc).record
    return None if record is None else str(record.code)


def _warning_lines(table: Mapping[str, Any]) -> list[str]:
    return [
        f"table {table['name']!r}: {_WARNING_TEXT.get(w['code'], 'warning ' + w['code'])}."
        for w in table["warnings"]
    ]


def _table_summary(core_table: Mapping[str, Any], scan: Any, shown_path: str, show: bool) -> dict:
    """Per-table facts: counts and names from the core, scanned rows from the profile."""
    fields = [safe_field_record(f) for f in core_table["fields"]]
    summary: dict[str, Any] = {
        "name": core_table["name"],
        "source": shown_path,
        "row_count": core_table["row_count"],
        "row_count_exact": core_table["row_count_exact"],
        "scanned_rows": core_table["scanned_rows"],
        "basis": core_table["basis"],
        "field_count": len(fields),
        "sample_strategy": scan.profile.sample_strategy,
        "pii_candidate_count": sum(1 for f in fields if f["pii_candidate"]),
        "model_hit_count": model_hit_counts(fields)["fields"],
        "reid_risk_score": scan.profile.reid_risk_score,
        "k_anonymity": scan.profile.k_anonymity,
        "quasi_identifier_groups": core_table["quasi_identifier_groups"],
        "key_candidates": core_table["key_candidates"],
        "warnings": list(core_table["warnings"]),
    }
    if show:
        summary["fields"] = fields
    return summary


def _flat_payload(
    t: Mapping[str, Any], saved: str | None, show: bool, detectors: list[dict[str, Any]]
) -> dict[str, Any]:
    """The long-standing single-file `--json` keys, unchanged."""
    payload: dict[str, Any] = {
        "command": "scan",
        "status": "ok",
        "source": t["source"],
        "row_count": t["row_count"],
        "row_count_exact": t["row_count_exact"],
        "scanned_rows": t["scanned_rows"],
        "basis": t["basis"],
        "field_count": t["field_count"],
        "sample_strategy": t["sample_strategy"],
        "pii_candidate_count": t["pii_candidate_count"],
        "model_hit_count": t["model_hit_count"],
        "pii_note": PII_NOTE,
        "reid_risk_score": t["reid_risk_score"],
        "quasi_identifier_groups": t["quasi_identifier_groups"],
        "detectors": detectors,
        "saved": saved,
    }
    if show:
        payload["fields"] = t["fields"]
    if t["warnings"]:
        payload["warnings"] = t["warnings"]
    return payload


def _multi_payload(
    tables: list[dict], saved: str | None, detectors: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "command": "scan",
        "status": "ok",
        "scan_schema": "scan-set/v1",
        "pii_note": PII_NOTE,
        "model_hit_count": sum(t["model_hit_count"] for t in tables),
        "tables": tables,
        "relationships": [],
        "detectors": detectors,
        "saved": saved,
    }


def render_fields(
    state: OutputState,
    field_records: list[dict],
    pii_candidate_count: int,
    *,
    sample: bool = False,
    models: bool = False,
) -> None:
    """The privacy-safe per-field table, then the honesty framing (H4).

    On a sampled scan the null and distinct columns say so in their headers.
    """
    state.console.print(accent(f"Fields ({len(field_records)}):"))
    tag = " (sample)" if sample else ""
    tbl = make_table("Field", "Type", f"Null rate{tag}", f"Distinct{tag}", "PII candidate")
    for f in field_records:
        pii_cell = ""
        if f["pii_candidate"]:
            pii_cell = "suggestion -- review"
            if f["detector_hits"]:
                pii_cell += f" [{', '.join(f['detector_hits'])}]"
        rate = f["null_rate"]
        tbl.add_row(
            f["name"],
            f["dtype"],
            "-" if rate is None else f"{rate:.1%}",
            str(f["distinct_count"]),
            pii_cell,
        )
    state.console.print(tbl)
    state.console.print()
    if models:
        _render_evidence(state, field_records)
    if pii_candidate_count > 0:
        render_pii_honesty(state, pii_candidate_count, models)


def _render_evidence(state: OutputState, field_records: list[dict]) -> None:
    """One evidence line per hit under the field's name, for each field a model flagged."""
    flagged = [f for f in field_records if f["model_hits"]]
    if not flagged:
        return
    state.console.print(accent("Evidence:"))
    for f in flagged:
        state.console.print(f"  {f['name']}", markup=False, highlight=False)
        for line in evidence_lines(f):
            state.console.print(f"    {line}", markup=False, highlight=False)
    state.console.print()


def render_pii_honesty(state: OutputState, pii_candidate_count: int, models: bool = False) -> None:
    """The profile-honesty framing block (H4): candidates are suggestions."""
    how = "pattern matching and the detector models" if models else "pattern matching"
    state.console.print(
        warn("PII candidates:"),
        f"{pii_candidate_count} field(s) flagged by {how}.",
    )
    state.console.print(
        " ", hint("These are SUGGESTIONS for review -- NOT authoritative classifications.")
    )
    state.console.print(
        " ",
        "Review each flagged field and choose the masking strategy that fits.",
        "Use",
        code("decoy list templates"),
        "to browse available templates.",
    )
    state.console.print()


def _score(score: float | None) -> str:
    return "n/a" if score is None else f"{score:.1f}"


def _pii_fact(count: int) -> str:
    if count > 0:
        return f"{count} field(s) -- suggestions only, review required"
    return "none detected"


def _model_hits_fact(counts: Mapping[str, int] | None) -> list[tuple[str, str]]:
    """The `Model hits` card row, only when a model ran (`counts` is None for a regex-only scan)."""
    if counts is None:
        return []
    detail = f"classifier {counts['classifier']}, ner {counts['ner']}"
    return [("Model hits", f"{counts['fields']} fields ({detail})")]


def _render_single(
    state: OutputState,
    t: Mapping[str, Any],
    saved: str | None,
    header_flag: str,
    line: str,
    hit_counts: Mapping[str, int] | None,
) -> None:
    k = t["k_anonymity"]
    facts: list[tuple[str, str]] = [
        ("Source", Path(t["source"]).name),
        ("Rows scanned", rows_scanned_text(t)),
        ("Columns", str(t["field_count"])),
        ("PII candidates", _pii_fact(t["pii_candidate_count"])),
        ("Reid risk", f"{_score(t['reid_risk_score'])} / 100 (k={k if k is not None else 'n/a'})"),
    ]
    if t["quasi_identifier_groups"]:
        qi = ", ".join("(" + " + ".join(g) + ")" for g in t["quasi_identifier_groups"])
        facts.append(("Quasi-identifiers", qi))
    facts.append(("Key candidates", key_candidates_text(t)))
    facts.append(("Detectors", line))
    facts.extend(_model_hits_fact(hit_counts))
    if saved is not None:
        facts.append(("Saved", saved))
        next_hint = f"decoy scan fields {saved}"
    else:
        name = Path(t["source"]).name
        next_hint = (
            f"decoy scan {name}{header_flag} --output scan.json  "
            "(then: decoy scan fields scan.json)"
        )
    render_card(state, command="decoy scan", facts=facts, next_hint=next_hint, status="ok")


def _render_multi(
    state: OutputState,
    tables: list[dict],
    saved: str | None,
    line: str,
    hit_counts: Mapping[str, int] | None,
) -> None:
    facts = [
        ("Tables", str(len(tables))),
        ("Rows scanned", f"{sum(t['scanned_rows'] for t in tables):,}"),
        ("PII candidates", _pii_fact(sum(t["pii_candidate_count"] for t in tables))),
        ("Detectors", line),
        *_model_hits_fact(hit_counts),
    ]
    if saved is not None:
        facts.append(("Saved", saved))
        next_hint = f"decoy scan fields {saved} --table {tables[0]['name']}"
    else:
        next_hint = "add --output scan.json to save this scan"
    render_card(state, command="decoy scan", facts=facts, next_hint=next_hint, status="ok")
    tbl = make_table("Table", "Rows scanned", "Columns", "PII candidates", "Reid risk", "Keys")
    for t in tables:
        tbl.add_row(
            f"{t['name']} <- {t['source']}",
            rows_scanned_text(t),
            str(t["field_count"]),
            str(t["pii_candidate_count"]),
            _score(t["reid_risk_score"]),
            key_candidates_text(t),
        )
    state.console.print(tbl)


def run_scan(
    state: OutputState,
    *,
    sources: Sequence[Path],
    show_fields: bool,
    rows: int,
    strategy: str,
    out: Path | None,
    fmt: str | None,
    layout: Path | None,
    has_header: bool | None,
    column_names: str | None,
    detectors: str | None = None,
    ner_model: str | None = None,
    saving: ScanSaveRequest | None = None,
) -> None:
    """The body of `decoy scan SOURCES...`. Exits through `typer.Exit`."""
    given = [str(Locator(str(p))) for p in sources]
    where: dict[str, Any] = {"source": given[0]} if len(given) == 1 else {"sources": given}
    streamed = out is not None and str(out) == "-"
    gate_refusal: tuple[str, str | None] | None = None
    try:
        if streamed and state.mode is not OutputMode.default:
            flag = "json" if state.mode is OutputMode.json else "quiet"
            raise ScanUsageError(
                f"--output - (stream the scan to stdout) cannot be combined with --{flag}: "
                "both own stdout.",
                "save to a file (--output scan.json), or drop the conflicting flag.",
            )
        descriptors, paths = resolve_sources(
            sources, fmt=fmt, layout=layout, has_header=has_header, column_names=column_names
        )
        pre_scan = _detectors.resolve_pre_scan(detectors, ner_model)
        if saving:
            saving.check(descriptors)  # the --save rule, before any read
        check_scan_options(rows, strategy)
        prepared = scan_prepared_sources({"sources": descriptors}, base_dir=Path.cwd())
    except (ScanUsageError, _detectors.DetectorsUsageError) as exc:
        _emit_error(state, where, str(exc), getattr(exc, "hint_text", None))
        raise typer.Exit(code=EXIT_USAGE) from None
    except scan_gate_refusals() as exc:
        # The engine's coded refusal names a table or key, never a value. Emitted below, after the
        # handler closes, so the exit carries no exception context. The gate opens no data file,
        # so this is a usage-class refusal (exit 1) and not a scan failure (exit 3).
        gate_refusal = scan_refusal_fields(exc)
    if gate_refusal is not None:
        _emit_error(state, where, gate_refusal[0], None, gate_refusal[1])
        raise typer.Exit(code=EXIT_USAGE)
    out_path: Path | None = out if (out is not None and not streamed) else None
    if out_path is not None:
        # The scan JSON would replace an input; same check `run` and `init` use.
        declared = (
            RunOutput(Phrase.SCAFFOLD_OUT, OutputKind.SCAFFOLD, out_path, replaces_final=False),
        )
        inputs = [*sources, *([layout] if layout is not None else [])]
        protected = tuple((Phrase.INPUT_FILE, p) for p in inputs)
        if resolved_output_collisions(declared, protected=protected) is not None:
            msg = "The output file is one of the input files; scan will not overwrite an input."
            _emit_error(state, where, msg, None, "scan.output_is_input")
            raise typer.Exit(code=EXIT_USAGE)
    # A model that cannot run refuses here, before the first table is read.
    _detectors.preflight(state, where, pre_scan)
    # The detail folder is taken before any read or output write; a refusal exits here.
    save_plan = saving.open(state, where) if saving else None

    try:
        with (
            detector_log(state, state.verbose),
            scan_multistage(state, ["Load source", "Profile columns", "Summarize"]) as ms,
        ):
            run = scan_descriptors(
                prepared, rows=rows, strategy=strategy, pre_scan=pre_scan, on_stage=ms.complete
            )
            core = run.core
            # PERSIST ONLY on --output (H7b). The file is the value-free core, written once
            # after every table succeeded, so a failed table leaves no partial file.
            if out_path is not None:
                write_local_target(out_path, core_bytes(core), WriteMode.REPLACE)
            ms.complete()
    except Exception as exc:
        # Never str(exc) and no traceback, with or without -v: engine parse errors can embed raw
        # cell data in the message and in frame locals. The class and the reason code say enough.
        failure = (_failure_message(exc), _failure_code(exc))
    else:
        failure = None
    if failure is not None:
        if save_plan:
            save_plan.discard()
        _emit_error(state, where, failure[0], None, failure[1])
        raise typer.Exit(code=EXIT_RUNTIME)

    outcome = save_plan.persist(state, where, core, run.result) if save_plan else None
    if streamed:
        emit_json_document(state, core, indent=None)
        if outcome:
            outcome.say(state, to_stderr=True)
        return

    saved = str(Locator(str(out_path))) if out_path else None
    members = _detectors.detector_members(core)
    line = _detectors.detectors_line(members)
    models = _detectors.has_models(members)
    hit_counts = (
        model_hit_counts([safe_field_record(f) for t in core["tables"] for f in t["fields"]])
        if models
        else None
    )
    tables = [
        _table_summary(ct, st, str(paths[ct["name"]]), show_fields)
        for ct, st in zip(core["tables"], run.result.tables, strict=True)
    ]
    single = len(tables) == 1
    if state.mode is OutputMode.json:
        payload = (
            _flat_payload(tables[0], saved, show_fields, members)
            if single
            else _multi_payload(tables, saved, members)
        )
        emit_json(state, {**payload, "library": outcome.to_json()} if outcome else payload)
        return
    if state.mode is OutputMode.quiet:
        return
    for t in tables:
        for line in _warning_lines(t):
            state.err_console.print(warn("warning:"), line)

    if single:
        header_flag = (
            "" if has_header is None else (" --has-header" if has_header else " --no-header")
        )
        _render_single(state, tables[0], saved, header_flag, line, hit_counts)
    else:
        _render_multi(state, tables, saved, line, hit_counts)
    if outcome:
        outcome.say(state)
    total_pii = sum(t["pii_candidate_count"] for t in tables)
    if show_fields:
        for t in tables:
            state.console.print()
            if not single:
                state.console.print(accent(f"Table {t['name']}"))
            render_fields(
                state, t["fields"], t["pii_candidate_count"], sample=is_sample(t), models=models
            )
    elif total_pii > 0:
        state.console.print()
        render_pii_honesty(state, total_pii, models)
        state.console.print(hint("Tip:"), "add", code("--show-fields"), "for per-field detail.")
