"""Apply the invariants to one executed cell (plan 4.6, oracle wiring).

This module reads a cell's source and output tables and calls the checkers in
`scripts/qa/invariants/`. It adds no checker of its own: every rule is I1 to I7. A violation names
an invariant, a surface and a position, never a value.

Readers: the standard `csv` module for CSV and TSV, pyarrow for Parquet and duckdb for DuckDB
(all product dependencies). A fixed-width target is not read, so its tables get no cell checks;
the exit, text and result-file checks still run.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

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


@dataclass
class Execution:
    """What running one cell left behind. `files` is keyed by base name."""

    code: int
    stdout: str
    stderr: str
    files: Mapping[str, bytes]
    wall_seconds: float = 0.0
    peak_rss_mib: int = 1
    timed_out: bool = False


def read_csv(blob: bytes, delimiter: str = ",") -> Rows:
    text = blob.decode("utf-8-sig")
    return [dict(r) for r in csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)]


def read_parquet(blob: bytes) -> Rows:
    import pyarrow.parquet as pq

    return pq.read_table(io.BytesIO(blob)).to_pylist()


def read_output(name: str, blob: bytes) -> Rows | None:
    """The rows of one output file, or None for a file this module does not read."""
    suffix = name.rsplit(".", 1)[-1]
    if suffix == "csv":
        return read_csv(blob)
    if suffix == "tsv":
        return read_csv(blob, "\t")
    if suffix == "parquet":
        return read_parquet(blob)
    return None


def read_source(spec: CellSpec, corpus: Path) -> dict[str, Rows]:
    """The source rows of a mask cell's item, by table."""
    item = spec.item
    assert item is not None
    folder = corpus / item.id
    if item.format == "duckdb":
        import duckdb

        con = duckdb.connect(str(folder / f"{item.id}.duckdb"), read_only=True)
        try:
            out = {}
            for table in spec.rules:
                cur = con.execute(f'SELECT * FROM "{table}"')
                names = [d[0] for d in cur.description]
                out[table] = [dict(zip(names, row)) for row in cur.fetchall()]
            return out
        finally:
            con.close()
    suffix = {"csv": "csv", "tsv": "tsv", "parquet": "parquet"}[item.format]
    return {
        table: read_output(f"{table}.{suffix}", (folder / f"{table}.{suffix}").read_bytes()) or []
        for table in spec.rules
    }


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


def _tables(spec: CellSpec, ex: Execution, source: Mapping[str, Rows]) -> list[Violation]:
    found: list[Violation] = []
    out = {
        n.rsplit(".", 1)[0]: r for n, b in ex.files.items() if (r := read_output(n, b)) is not None
    }
    for table in spec.rules:
        rows_in, rows_out = source[table], out.get(table)
        if rows_out is None:
            continue
        if spec.subset:
            found += i4_rows.check_subset(table, len(rows_in), len(rows_out))
        else:
            found += i4_rows.check_mask(table, len(rows_in), len(rows_out), 0, 0)
            found += i1_leaks.check_cells(table, _ruled(spec, table, rows_in), rows_in, rows_out)
        if rows_in and rows_out:
            want = [(c, "") for c in rows_in[0]]
            found += i5_schema.check_schema(table, want, [(c, "") for c in rows_out[0]])
    for fk in spec.foreign_keys:
        if fk.parent in out and fk.child in out:
            found += i2_foreign_keys.check_fk(
                "remap", fk.child, source[fk.parent], source[fk.child], out[fk.parent],
                out[fk.child], fk.parent_cols, fk.child_cols,
            )  # fmt: skip
    return found


def _generated(spec: CellSpec, ex: Execution) -> list[Violation]:
    found: list[Violation] = []
    for name, blob in ex.files.items():
        rows = read_output(name, blob)
        table = name.rsplit(".", 1)[0]
        if rows is not None and table in spec.configured_rows:
            found += i4_rows.check_generate(table, len(rows), spec.configured_rows[table])
    return found


def _text(ex: Execution, needles: Sequence[bytes], refusal: RefusalSet) -> list[Violation]:
    texts = {k: v for k, v in (("stdout", ex.stdout), ("stderr", ex.stderr)) if v}
    found = i7_errors.check_text(texts, needles, refusal) if texts else []
    results = {n: ("run-result-files", b) for n, b in ex.files.items() if n.endswith(".json")}
    if results:
        try:
            leaks = sweep(results, needles, load_registry(), refusal)
        except NothingRead:
            leaks = []
        found += [Violation("I7", s.surface, s.coordinate, "result-file") for s in leaks]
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
    """Every violation of I1 to I7 that one executed cell shows."""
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
    if partner is not None:
        found += i3_repeat.compare(
            ex.files, partner.files, result_files=[n for n in ex.files if n.endswith(".json")]
        )
    return found
