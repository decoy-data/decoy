"""What the files of one run hold, judged with the QA invariants (`scripts/qa/invariants`).

The rules come from the job's own pipeline. A mask run is read against the tier it masked: I1 on
the cells and on the text the run left (its captured output and library records), I2, I4 and I5.
A generated run has no source: I2, I4 and I5 against the pipeline.

Each check says how much it read and counts what it found by table, column and a fixed word, so
the record holds no value. A check that read nothing is a finding.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml
from scripts.qa.invariants import (
    Rows,
    i1_leaks,
    i2_foreign_keys,
    i4_rows,
    i5_schema,
    i7_errors,
    with_nulls,
)
from scripts.qa.matrix.checks import read_csv, read_parquet
from scripts.qa.sweep import NothingRead

# The library records of a run, by kind, and the surface the sweep reads each as.
RECORD_SURFACES = {"evidence": "evidence-manifests", "run-result": "run-result-files"}
_NOTHING = "read-nothing"


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: Rows


def kind_of(values: Sequence[object]) -> str:
    """What the non-null cells of a text column all look like. A CSV file has no other type."""
    shapes = {
        "date": r"\d{4}-\d\d-\d\d",
        "datetime": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",
        "number": r"-?\d+(\.\d+)?",
    }
    cells = [str(v) for v in values if v is not None]
    if not cells:
        return "empty"
    return next((k for k, p in shapes.items() if all(re.fullmatch(p, c) for c in cells)), "text")


def read_table(path: Path) -> Table:
    """One CSV or Parquet file, with the column names that a table with no rows has too."""
    blob = path.read_bytes()
    if path.suffix == ".parquet":
        return Table(pq.read_schema(io.BytesIO(blob)).names, with_nulls(read_parquet(blob)))
    head = next(csv.reader(io.StringIO(blob.decode("utf-8-sig"), newline="")), [])
    return Table(head, with_nulls(read_csv(blob)))


class _Check:
    """What one invariant read and found."""

    def __init__(self) -> None:
        self.read = 0
        self.found: Counter[str] = Counter()

    def add(self, coordinate: str, kind: str) -> None:
        """`coordinate` is `table/column/row`; the row is left out, so that the record stays short."""
        table, column, _row = coordinate.split("/")
        self.found[f"{table}/{column}/{kind}"] += 1

    def record(self) -> dict[str, Any]:
        found = dict(sorted(self.found.items())) if self.read else {_NOTHING: 1}
        return {"read": self.read, "found": found}


Checks = dict[str, dict[str, Any]]


def problems(checks: Checks) -> list[str]:
    """The names of the checks that did not pass."""
    return [f"output-{name}" for name, check in checks.items() if check["found"]]


def _kinds(table: Table) -> list[tuple[str, str]]:
    return [(c, kind_of([row[c] for row in table.rows])) for c in table.columns]


def _cells(
    rules: Mapping[str, Mapping[str, i1_leaks.Rule]],
    source: Mapping[str, Table],
    output: Mapping[str, Table],
) -> _Check:
    check = _Check()
    for table, columns in rules.items():
        before, after = source[table].rows, output[table].rows
        replaced = [c for c, rule in columns.items() if rule.strategy != "passthrough"]
        check.read += sum(row[c] is not None for row in before for c in replaced)
        for violation in i1_leaks.check_cells(table, columns, before, after):
            check.add(violation.coordinate, violation.kind)
        if len(before) == len(after):
            for coordinate in i1_leaks.erased_cells(table, columns, before, after):
                check.add(coordinate, "erased")
    return check


def _texts(
    rules: Mapping[str, Mapping[str, i1_leaks.Rule]],
    source: Mapping[str, Table],
    texts: Mapping[str, str],
) -> _Check:
    check = _Check()
    values = {
        row[column]
        for table, columns in rules.items()
        for column, rule in columns.items()
        if rule.strategy != "passthrough"
        for row in source[table].rows
    } - {None}
    # A run that left no record has not been read: its absence must not count as clean.
    if not set(RECORD_SURFACES.values()) <= {name for name, text in texts.items() if text}:
        return check
    try:
        found = i7_errors.check_text(texts, [], None, values)
    except NothingRead:
        return check
    check.read = len(values)
    for violation in found:
        check.found[f"{violation.surface}/source-value"] += 1
    return check


def _mask_keys(
    config: Mapping[str, Any], source: Mapping[str, Table], output: Mapping[str, Table]
) -> _Check:
    check = _Check()
    for relationship in config.get("relationships", []):
        parent, key = relationship["parent"]["table"], relationship["parent"]["columns"]
        before, after = source[parent].rows, output[parent].rows
        # Rows are matched by position, so a table with another row count is left to I4.
        aligned = len(before) == len(after)
        if aligned:
            for i in i2_foreign_keys.merged_parents(before, after, key):
                check.add(f"{parent}/{'+'.join(key)}/{i}", "merged")
        for child in relationship["children"]:
            table, columns = child["table"], child["columns"]
            was, now = source[table].rows, output[table].rows
            check.read += sum(all(row[c] is not None for c in columns) for row in was)
            policy = relationship["orphan_policy"]
            for violation in i2_foreign_keys.check_fk(
                policy, table, before, was, after, now, key, columns
            ):
                check.add(violation.coordinate, violation.kind)
            if aligned and len(was) == len(now):
                for i in i2_foreign_keys.wrong_parents(before, after, was, now, key, columns):
                    check.add(f"{table}/{'+'.join(columns)}/{i}", "wrong-parent")
    return check


def _mask(
    config: Mapping[str, Any],
    source: Mapping[str, Table],
    output: Mapping[str, Table],
    reported: Mapping[str, Any],
    texts: Mapping[str, str],
) -> Checks:
    rules = {
        t["name"]: {c["name"]: i1_leaks.rule_of(c) for c in t["columns"]} for t in config["tables"]
    }
    rows, schema = _Check(), _Check()
    for table in rules:
        was, now = source[table], output[table]
        errors = reported[table]["row_errors"] or 0
        rows.read += len(was.rows)
        for violation in i4_rows.check_mask(table, len(was.rows), len(now.rows), 0, errors):
            rows.add(violation.coordinate, violation.kind)
        if reported[table]["rows_out"] != len(now.rows):
            rows.add(f"{table}/-/-", "reported-count")
        schema.read += len(was.columns)
        for violation in i5_schema.check_schema(table, _kinds(was), _kinds(now)):
            schema.add(violation.coordinate, violation.kind)
    checks = {"i1": _cells(rules, source, output), "i1-text": _texts(rules, source, texts)}
    if config.get("relationships"):
        checks["i2"] = _mask_keys(config, source, output)
    checks |= {"i4": rows, "i5": schema}
    return {name: check.record() for name, check in checks.items()}


def _generated(config: Mapping[str, Any], output: Mapping[str, Table]) -> Checks:
    keys, rows, schema = _Check(), _Check(), _Check()
    for spec in config["tables"]:
        table, columns = spec["name"], spec["generate_columns"]
        have = output[table]
        rows.read += len(have.rows)
        for violation in i4_rows.check_generate(table, len(have.rows), spec["row_count"]):
            rows.add(violation.coordinate, violation.kind)
        want = [(c["name"], "number" if c["type"] == "distribution" else "text") for c in columns]
        schema.read += len(want)
        for violation in i5_schema.check_schema(table, want, _kinds(have)):
            schema.add(violation.coordinate, violation.kind)
        for column in columns:
            if column["type"] != "reference":
                continue
            name, key = column["name"], column["reference_column"]
            parents = output[column["reference_table"]].rows
            keys.read += sum(row[name] is not None for row in have.rows)
            for i, row in enumerate(have.rows):
                if row[name] is None:  # an empty key joins nothing and would pass `check_fk`
                    keys.add(f"{table}/{name}/{i}", "empty")
            for violation in i2_foreign_keys.check_fk(
                "remap", table, [], [], parents, have.rows, [key], [name]
            ):
                keys.add(violation.coordinate, violation.kind)
    checks = {"i4": rows, "i5": schema}
    if any(c["type"] == "reference" for t in config["tables"] for c in t["generate_columns"]):
        checks = {"i2": keys} | checks
    return {name: check.record() for name, check in checks.items()}


def _read_all(folder: Path, files: Mapping[str, str], tables: Iterable[str]) -> dict[str, Table]:
    return {table: read_table(folder / files[table]) for table in tables}


def check(
    pipeline: Path,
    mode: str,
    files: Mapping[str, str],
    source: Path,
    folder: Path,
    envelope: object,
    texts: Mapping[str, str],
) -> Checks:
    """The checks of one run. `files` names each table's file in the run `folder`, `source` holds
    the tier, and `texts` maps a surface to what the run left as text.

    A file or a result that cannot be read this way is one finding of its own, named by the type
    of the error only.
    """
    try:
        config = yaml.safe_load(pipeline.read_text(encoding="utf-8"))
        names: Sequence[str] = [t["name"] for t in config["tables"]]
        output = _read_all(folder, files, names)
        if mode != "mask":
            return _generated(config, output)
        was = _read_all(source, {name: f"{name}.csv" for name in names}, names)
        reported = {t["name"]: t for t in envelope["result"]["tables"]}  # type: ignore[index]
        return _mask(config, was, output, reported, texts)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        return {"files": {"read": 0, "found": {type(error).__name__: 1}}}
