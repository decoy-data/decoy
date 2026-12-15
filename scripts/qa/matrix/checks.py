"""Apply the invariants to one executed cell (plan 4.6, oracle wiring).

This module reads a cell's source and output tables and calls the checkers in
`scripts/qa/invariants/`. It adds no checker of its own: every rule is I1 to I7. A violation names
an invariant, a surface and a position, never a value.

One reader serves each format: the standard `csv` module for CSV and TSV, pyarrow for Parquet,
duckdb for DuckDB and a column layout for fixed-width. A table that cannot be read, and a
configured target that is missing, are findings, never an abort of the matrix.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from scripts.qa.corpus import shapes
from scripts.qa.invariants import (
    Rows,
    Violation,
    i1_leaks,
    i2_foreign_keys,
    i3_repeat,
    i4_rows,
    i5_schema,
    i6_exit,
    i7_errors,
)
from scripts.qa.matrix.cells import CellSpec
from scripts.qa.sweep import NothingRead, RefusalSet, load_registry, sweep

EXPECT = {"pass": "success", "refused": "refusal", "usage": "usage"}
_EMAIL = re.compile(r"\S+@example\.invalid")
_PHONE = re.compile(r"555-\d+")
_NAME = re.compile(r"this is (.+?)\.")
# What a column of each corpus kind reads back as, by output format. Delimited and fixed-width
# files hold text only; Parquet keeps the type.
_PARQUET_TYPE = {"int": "int", "float": "float", "text": "str", "date": "str"}
_UNTYPED = frozenset({"bucketize"})  # the output type of these is not fixed by the config


@dataclass
class Execution:
    """What running one cell left behind.

    `files` holds the configured data outputs and the evidence file, by base name. `extra` holds
    every other file the run left (its logs, a result or vault file) as `name: (surface, bytes)`.
    """

    code: int
    stdout: str
    stderr: str
    files: Mapping[str, bytes]
    wall_seconds: float = 0.0
    peak_rss_mib: int = 1
    timed_out: bool = False
    extra: Mapping[str, tuple[str, bytes]] = field(default_factory=dict)


def read_csv(blob: bytes, delimiter: str = ",") -> Rows:
    text = blob.decode("utf-8-sig")
    return [dict(r) for r in csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)]


def read_parquet(blob: bytes) -> Rows:
    import pyarrow.parquet as pq

    return pq.read_table(io.BytesIO(blob)).to_pylist()


def read_fixed(blob: bytes, layout: Mapping[str, object]) -> Rows:
    """Rows of a fixed-width file by its column layout; a first line that repeats the column
    names is a header."""
    columns = layout["columns"]
    lines = blob.decode("utf-8").splitlines()
    rows = [
        {c["name"]: ln[c["start"] : c["start"] + c["width"]].strip() for c in columns}  # type: ignore[index]
        for ln in lines
    ]
    names = {c["name"]: c["name"] for c in columns}  # type: ignore[index]
    return rows[1:] if rows and rows[0] == names else rows


def read_table(name: str, blob: bytes, layout: Mapping[str, object] | None = None) -> Rows | None:
    """The rows of one file by its suffix, or None for a file that is not a data table."""
    suffix = name.rsplit(".", 1)[-1]
    if suffix == "csv":
        return read_csv(blob)
    if suffix == "tsv":
        return read_csv(blob, "\t")
    if suffix == "parquet":
        return read_parquet(blob)
    if suffix == "fwf" and layout is not None:
        return read_fixed(blob, layout)
    return None


def _duckdb_tables(path: Path, tables: Sequence[str]) -> dict[str, Rows]:
    import duckdb

    con = duckdb.connect(str(path), read_only=True)
    try:
        out = {}
        for table in tables:
            cur = con.execute(f'SELECT * FROM "{table}"')
            names = [d[0] for d in cur.description]
            out[table] = [dict(zip(names, row)) for row in cur.fetchall()]
        return out
    finally:
        con.close()


def read_source(spec: CellSpec, corpus: Path) -> dict[str, Rows]:
    """The source rows of a mask cell's item, by table. The corpus is ours, so a read error here
    is a harness fault and is allowed to raise."""
    item = spec.item
    assert item is not None
    folder = corpus / item.id
    if item.format == "duckdb":
        return _duckdb_tables(folder / f"{item.id}.duckdb", list(spec.rules))
    out = {}
    for table in spec.rules:
        source = spec.config["sources"][table]  # type: ignore[index]
        blob = Path(source["path"]).read_bytes()  # type: ignore[index]
        rows = read_table(Path(source["path"]).name, blob, source.get("layout"))  # type: ignore[attr-defined]
        out[table] = [] if rows is None else rows
    return out


def _entities(source: Rows, column: str) -> tuple[tuple[str, ...], ...]:
    """The planted entities of each free-text cell: its name, e-mail address and phone number."""
    found = []
    for row in source:
        text = str(row.get(column) or "")
        found.append(tuple(m.group(0) for p in (_EMAIL, _PHONE) for m in [p.search(text)] if m)
                     + tuple(m.group(1) for m in [_NAME.search(text)] if m))  # fmt: skip
    return tuple(found)


def _ruled(spec: CellSpec, table: str, source: Rows) -> dict[str, i1_leaks.Rule]:
    rules = dict(spec.rules[table])
    for column, rule in rules.items():
        if rule.strategy == "text_redact":
            rules[column] = replace(rule, entities=_entities(source, column))
    return rules


def _v(invariant: str, table: str, kind: str) -> Violation:
    return Violation(invariant, "output-data-files", f"{table}/-/-", kind)


def _outputs(spec: CellSpec, ex: Execution) -> tuple[dict[str, Rows], list[Violation]]:
    """Every configured target, read. A missing one or an unreadable one is a violation."""
    out: dict[str, Rows] = {}
    found: list[Violation] = []
    for table, target in spec.config["targets"].items():  # type: ignore[attr-defined]
        name = Path(target["path"]).name
        if name not in ex.files:
            found.append(_v("I4", table, "missing-output"))
            continue
        try:
            rows = read_table(name, ex.files[name], target.get("layout"))
        except Exception:  # any decoder's error on bad product output is a finding, not a crash
            found.append(_v("I5", table, "unreadable"))
            continue
        out[table] = [] if rows is None else rows
    return out, found


def _types(
    spec: CellSpec, table: str, columns: Sequence[str], parquet: bool
) -> list[tuple[str, str]]:
    """What each column of one output table should read back as, from the corpus kinds."""
    assert spec.item is not None
    kinds = {
        c.name: c.kind
        for t in shapes.build(spec.item.shapes[0], 5, 0).tables
        if t.name == table
        for c in t.columns
    }
    rules = spec.rules[table]
    expected = []
    for name in columns:
        rule = rules.get(name)
        if rule is not None and rule.strategy == "categorical":
            expected.append((name, "str"))
        elif rule is not None and rule.strategy in _UNTYPED:
            expected.append((name, "*"))
        else:
            expected.append((name, _PARQUET_TYPE[kinds.get(name, "text")] if parquet else "str"))
    return expected


def _actual_types(rows: Rows, want: Mapping[str, str]) -> list[tuple[str, str]]:
    """The column types of the first row. A null, or a column whose type the config does not fix,
    counts as what is expected, so only a real type change is reported."""
    first = rows[0]
    return [
        (n, want.get(n, "*") if first[n] is None or want.get(n) == "*" else type(first[n]).__name__)
        for n in first
    ]


def _tables(spec: CellSpec, ex: Execution, source: Mapping[str, Rows]) -> list[Violation]:
    out, found = _outputs(spec, ex)
    for table in spec.rules:
        rows_in, rows_out = source[table], out.get(table)
        if rows_out is None:
            continue
        if spec.subset:
            found += i4_rows.check_subset(table, len(rows_in), len(rows_out))
        else:
            found += i4_rows.check_mask(table, len(rows_in), len(rows_out), 0, 0)
            found += i1_leaks.check_cells(table, _ruled(spec, table, rows_in), rows_in, rows_out)
        if rows_out:
            parquet = spec.config["targets"][table]["format"] == "parquet"  # type: ignore[index]
            want = _types(spec, table, list(rows_in[0] if rows_in else rows_out[0]), parquet)
            found += i5_schema.check_schema(table, want, _actual_types(rows_out, dict(want)))
    for fk in spec.foreign_keys:
        if fk.parent in out and fk.child in out:
            found += i2_foreign_keys.check_fk(
                "remap", fk.child, source[fk.parent], source[fk.child], out[fk.parent],
                out[fk.child], fk.parent_cols, fk.child_cols,
            )  # fmt: skip
    return found


def _generated(spec: CellSpec, ex: Execution) -> list[Violation]:
    """Every configured table is present with its row count, and every reference joins."""
    if "--rows" in spec.argv:  # a preview writes nothing; its scaled rows are printed
        return [] if ex.stdout.strip() else [_v("I4", "preview", "no-preview")]
    out, found = _outputs(spec, ex)
    for table, rows in out.items():
        found += i4_rows.check_generate(table, len(rows), spec.configured_rows[table])
    for table in spec.config["tables"]:  # type: ignore[attr-defined]
        for column in table["generate_columns"]:
            parent = column.get("reference_table")
            if parent in out and table["name"] in out:
                found += i2_foreign_keys.check_fk(
                    "remap", table["name"], [], [], out[parent], out[table["name"]],
                    [column["reference_column"]], [column["name"]],
                )  # fmt: skip
    return found


def _text(ex: Execution, needles: Sequence[bytes], refusal: RefusalSet) -> list[Violation]:
    texts = {k: v for k, v in (("stdout", ex.stdout), ("stderr", ex.stderr)) if v}
    found = i7_errors.check_text(texts, needles, refusal) if texts else []
    captures = dict(ex.extra)
    captures |= {n: ("run-result-files", b) for n, b in ex.files.items() if n.endswith(".json")}
    if captures:
        try:
            leaks = sweep(captures, needles, load_registry(), refusal)
        except NothingRead:
            leaks = []
        found += [Violation("I7", s.surface, s.coordinate, "file") for s in leaks]
    return found


def judge(
    spec: CellSpec,
    ex: Execution,
    needles: Sequence[bytes],
    refusal: RefusalSet,
    *,
    source: Mapping[str, Rows] | None = None,
    partner: Execution | None = None,
) -> list[Violation]:
    """Every violation of I1 to I7 that one executed cell shows. A stalled run is not judged."""
    if ex.timed_out:
        return []
    json_text = ex.stdout if "--json" in spec.argv and ex.code == 0 else None
    verdict = i6_exit.classify(
        ex.code, ex.stdout, ex.stderr, expect=EXPECT[spec.expect],
        reason_code=spec.reason_code, json_text=json_text,
    )  # fmt: skip
    found = [Violation("I6", "stderr", "-", verdict.reason)] if verdict.finding else []
    found += _text(ex, needles, refusal)
    if ex.code == 0 and spec.expect == "pass":
        found += (
            _generated(spec, ex) if spec.matrix == "generate" else _tables(spec, ex, source or {})
        )
    if partner is not None and not partner.timed_out:
        results = [n for n in ex.files if n.endswith(".json")]
        found += i3_repeat.compare(ex.files, partner.files, result_files=results)
    return found
