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
import json
import posixpath
import re
from collections.abc import Collection, Mapping, Sequence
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
from scripts.qa.matrix.cells import CellSpec, expected
from scripts.qa.sweep import NothingRead, RefusalSet, hits, load_registry, sweep

from decoy.cli import evidence

SURFACE = {"evidence": "evidence-manifests", "vault": "vault-files"}  # by artifact kind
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
    run: str = ""  # the run folder the tables are expected in; see `cells.expected`
    stray: tuple[str, ...] = ()  # entries of `out/` the layout does not document


def read_csv(blob: bytes, delimiter: str = ",", columns: Collection[str] | None = None) -> Rows:
    """Rows by the header. A header with a repeated or unexpected name, or a row of another width,
    is malformed before any dict is built, so no cell is shifted, merged or dropped."""
    lines = list(csv.reader(io.StringIO(blob.decode("utf-8-sig"), newline=""), delimiter=delimiter))
    head = lines[0] if lines else []
    if len(set(head)) != len(head) or (columns is not None and set(head) != set(columns)):
        raise ValueError("bad header")
    if any(len(r) != len(head) for r in lines[1:]):
        raise ValueError("ragged row")
    return [dict(zip(lines[0], r)) for r in lines[1:]]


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


def read_table(
    name: str,
    blob: bytes,
    layout: Mapping[str, object] | None = None,
    columns: Collection[str] | None = None,
) -> Rows | None:
    """The rows of one file by its suffix, or None for a file that is not a data table."""
    suffix = name.rsplit(".", 1)[-1]
    if suffix == "csv":
        return read_csv(blob, ",", columns)
    if suffix == "tsv":
        return read_csv(blob, "\t", columns)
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
    """The one gate every later check reads through. Each table must be delivered where `expected`
    says, readable, with exactly its columns, and each requested artifact must be there (evidence
    must be a valid manifest). Anything else is a violation, and a bad table is left out, so no
    check judges a table of another shape."""
    out: dict[str, Rows] = {}
    found: list[Violation] = []
    tables, artifacts = expected(spec, ex.run)
    for table, (path, columns) in tables.items():
        target = spec.config["targets"][table]  # type: ignore[index]
        if any(k != path and posixpath.basename(k) == posixpath.basename(path) for k in ex.extra):
            found.append(_v("I4", table, "misplaced-output"))  # a same-name file anywhere else
        if path not in ex.files:
            found.append(_v("I4", table, "missing-output"))
            continue
        try:
            rows = read_table(path, ex.files[path], target.get("layout"), columns) or []
        except Exception:  # any decoder's error on bad product output is a finding, not a crash
            found.append(_v("I5", table, "unreadable"))
            continue
        if rows and set(rows[0]) != columns:
            found.append(_v("I5", table, "columns"))
            continue
        out[table] = rows
    for path, kind in artifacts.items():
        if path not in ex.files:
            found.append(_v("I4", kind, "missing-artifact"))
        elif kind == "evidence":
            try:
                evidence.check_manifest(json.loads(ex.files[path]))
            except ValueError:  # `ManifestError` is one
                found.append(_v("I5", kind, "malformed-artifact"))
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


def _tables(spec: CellSpec, out: Mapping[str, Rows], source: Mapping[str, Rows]) -> list[Violation]:
    found: list[Violation] = []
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


def _generated(spec: CellSpec, ex: Execution, out: Mapping[str, Rows]) -> list[Violation]:
    """Every configured table has its row count, and every reference joins."""
    if "--rows" in spec.argv:  # a preview writes nothing; its scaled rows are printed
        return [] if ex.stdout.strip() else [_v("I4", "preview", "no-preview")]
    found: list[Violation] = []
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


def _text(
    spec: CellSpec, ex: Execution, needles: Sequence[bytes], refusal: RefusalSet
) -> list[Violation]:
    texts = {k: v for k, v in (("stdout", ex.stdout), ("stderr", ex.stderr)) if v}
    found = i7_errors.check_text(texts, needles, refusal) if texts else []
    captures = dict(ex.extra)
    artifacts = expected(spec)[1]
    captures |= {p: (SURFACE[k], ex.files[p]) for p, k in artifacts.items() if p in ex.files}
    if captures:
        try:
            leaks = sweep(captures, needles, load_registry(), refusal)
        except NothingRead:
            leaks = []
        found += [Violation("I7", s.surface, s.coordinate, "file") for s in leaks]
    return found


def _secret_scan(ex: Execution, out: Mapping[str, Rows], keys: Sequence[bytes]) -> list[Violation]:
    """The one scan for the run's secrets: the pass secrets and the cell's keys in every form. It
    reads the raw bytes of every collected file and every decoded cell of a gated table, a binary
    cell as the bytes it holds."""
    blobs = {**ex.files, **{n: b for n, (_, b) in ex.extra.items()}}
    found = [
        Violation("I7", "output-data-files", f"{n}/-/-", "key")
        for n, b in blobs.items()
        if hits(b, keys)
    ]
    for table, rows in out.items():
        cells = (v for r in rows for v in r.values())
        if any(hits(v if isinstance(v, bytes) else str(v).encode(), keys) for v in cells):
            found.append(_v("I7", table, "key"))
    return found


def judge(
    spec: CellSpec,
    ex: Execution,
    needles: Sequence[bytes],
    refusal: RefusalSet,
    *,
    source: Mapping[str, Rows] | None = None,
    partner: Execution | None = None,
    keys: Sequence[bytes] = (),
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
    found += [_v("I4", "out", "misplaced-output")] * bool(ex.stray)  # a preview has strays too
    found += _text(spec, ex, needles, refusal)
    out: dict[str, Rows] = {}
    if ex.code == 0 and spec.expect == "pass":
        gated = "--rows" not in spec.argv  # a preview writes no tables
        out, gate = _outputs(spec, ex) if gated else ({}, [])
        found += gate
        found += (
            _generated(spec, ex, out)
            if spec.matrix == "generate"
            else _tables(spec, out, source or {})
        )
    found += _secret_scan(ex, out, keys)
    if partner is not None and not partner.timed_out:

        def data(e: Execution, s: CellSpec) -> dict[str, bytes]:
            return {t: e.files[p] for t, (p, _) in expected(s, e.run)[0].items() if p in e.files}

        found += i3_repeat.compare(data(ex, spec), data(partner, spec.partner or spec))
    return found
