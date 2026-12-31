"""What the files of one run hold, judged with the QA invariants (`scripts/qa/invariants`).

The rules come from the job's own pipeline. A mask run is read against the tier it masked: I1 on
the cells and on the text the run left (its captured output and library records), I2, I4 and I5.
A generated run has no source: I2, I4 and I5 against the pipeline. The text a run left is searched
by the policy of the captured streams (`_watch.py`), and the row counts it reported are held against
the rows in its files.

Each check says how much it read and counts what it found by table, column and a fixed word, so
the record holds no value. A check that read nothing is a finding.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml
from decoy_engine.io import PANDAS_DEFAULT_NA_VALUES
from scripts.qa.invariants import (
    Rows,
    i1_leaks,
    i2_foreign_keys,
    i4_rows,
    i5_schema,
    with_nulls,
)
from scripts.qa.matrix.checks import read_csv, read_parquet
from scripts.qa.prodsim import _watch
from scripts.qa.sweep import RefusalSet

# The library records that a run owes, by kind, and the surface each is reported as. The isolation
# check pairs the same kinds (`_isolation.py`).
RECORD_SURFACES = {"evidence": "evidence-manifests", "run-result": "run-result-files"}
_NOTHING = "read-nothing"
# The words that the CSV reader takes for an empty cell, the engine's own list.
READER_WORDS = frozenset(PANDAS_DEFAULT_NA_VALUES) - {""}


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: Rows
    # The field types a Parquet file states. A CSV file states none.
    types: list[tuple[str, str]] | None = None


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
        schema = pq.read_schema(io.BytesIO(blob))
        types = [(field.name, str(field.type)) for field in schema]
        # A Parquet file has its own null, so its empty text stays a text.
        return Table(schema.names, read_parquet(blob), types)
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
        found = dict(sorted(self.found.items()))
        if not (self.read or found):
            found = {_NOTHING: 1}
        return {"read": self.read, "found": found}


Checks = dict[str, dict[str, Any]]


def problems(checks: Checks) -> list[str]:
    """The names of the checks that did not pass."""
    return [f"output-{name}" for name, check in checks.items() if check["found"]]


def note(checks: Checks | None) -> str:
    """What the printed line of a job says beside its verdict."""
    emptied = (checks or {}).get("i1", {}).get("emptied_words", {})
    return "".join(f" (emptied_words {where}: {count})" for where, count in emptied.items())


def _kinds(table: Table) -> list[tuple[str, str]]:
    return [(c, kind_of([row[c] for row in table.rows])) for c in table.columns]


def _read_all(folder: Path, files: Mapping[str, str], tables: Iterable[str]) -> dict[str, Table]:
    return {table: read_table(folder / files[table]) for table in tables}


def _rules(config: Mapping[str, Any]) -> dict[str, dict[str, i1_leaks.Rule]]:
    return {
        t["name"]: {c["name"]: i1_leaks.rule_of(c) for c in t["columns"]} for t in config["tables"]
    }


def _declared(config: Mapping[str, Any], tier: Path) -> dict[str, Table]:
    """The source of each table: the file its pipeline declares, which must be one of the tier."""
    found = {}
    for table in config["tables"]:
        path = (tier / config["sources"][table["name"]]["path"]).resolve()
        if not path.is_relative_to(tier.resolve()):
            raise ValueError("a source outside the tier")
        found[table["name"]] = read_table(path)
    return found


def _cells(
    rules: Mapping[str, Mapping[str, i1_leaks.Rule]],
    source: Mapping[str, Table],
    output: Mapping[str, Table],
) -> dict[str, Any]:
    check, unread, emptied = _Check(), [], Counter()
    forbidden = i1_leaks.originals({name: table.rows for name, table in source.items()})
    for table, columns in rules.items():
        before, after = source[table].rows, output[table].rows
        for column in columns:
            cells = sum(row[column] is not None for row in before)
            check.read += cells
            if not cells:  # a column the tier leaves empty: said, not failed
                unread.append(f"{table}/{column}")
        for violation in i1_leaks.check_cells(table, columns, before, after, forbidden=forbidden):
            check.add(violation.coordinate, violation.kind)
        if len(before) == len(after):
            # A Parquet file has its own null, so no word of it reads as an empty cell.
            words = READER_WORDS if source[table].types is None else frozenset()
            for coordinate in i1_leaks.erased_cells(table, columns, before, after):
                check.add(coordinate, "erased")
            for coordinate in i1_leaks.changed_cells(table, columns, before, after, words):
                check.add(coordinate, "changed")
            found = i1_leaks.emptied_words(table, columns, before, after, words)
            emptied.update(coordinate.rpartition("/")[0] for coordinate in found)
    return {**check.record(), "unread": unread, "emptied_words": dict(sorted(emptied.items()))}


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
            keyed = sum(all(row[c] is not None for c in columns) for row in was)
            check.read += keyed
            if not keyed:
                check.found[f"{table}/{'+'.join(columns)}/{_NOTHING}"] += 1
            policy = relationship["orphan_policy"]
            for violation in i2_foreign_keys.check_fk(
                policy, table, before, was, after, now, key, columns
            ):
                check.add(violation.coordinate, violation.kind)
            if aligned and len(was) == len(now):
                for i in i2_foreign_keys.wrong_parents(before, after, was, now, key, columns):
                    check.add(f"{table}/{'+'.join(columns)}/{i}", "wrong-parent")
    return check


def _types(check: _Check, table: str, want: Sequence[tuple[str, str]], have: Table) -> None:
    """A Parquet file says what each field is, which its printed values do not."""
    if have.types is None:
        return
    check.read += len(have.types)
    for violation in i5_schema.check_schema(table, want, have.types):
        check.add(violation.coordinate, "file-" + violation.kind)


def _mask(
    config: Mapping[str, Any],
    source: Mapping[str, Table],
    output: Mapping[str, Table],
    reported: Mapping[str, Any],
) -> Checks:
    rules = _rules(config)
    rows, schema = _Check(), _Check()
    for table in rules:
        was, now = source[table], output[table]
        errors = reported[table]["row_errors"] or 0
        rows.read += len(was.rows)
        for violation in i4_rows.check_mask(table, len(was.rows), len(now.rows), 0, errors):
            rows.add(violation.coordinate, violation.kind)
        schema.read += len(was.columns)
        for violation in i5_schema.check_schema(table, _kinds(was), _kinds(now)):
            schema.add(violation.coordinate, violation.kind)
        # Every column of a CSV source is text, and a mask run keeps it text.
        _types(schema, table, [(name, "string") for name in was.columns], now)
    checks = {"i1": _cells(rules, source, output)}
    if config.get("relationships"):
        checks["i2"] = _mask_keys(config, source, output).record()
    return checks | {"i4": rows.record(), "i5": schema.record()}


def _field_type(column: Mapping[str, Any]) -> str:
    """The Parquet type of a generated column, as the pipeline asks for it."""
    declared = re.fullmatch(r"decimal\((\d+)\)", str(column.get("output_type", "")))
    return f"decimal128(38, {declared[1]})" if declared else "string"


def _unique_keys(config: Mapping[str, Any]) -> set[tuple[str, str]]:
    """Every column the pipeline declares unique, and every column that a reference names."""
    columns = [(t["name"], c) for t in config["tables"] for c in t["generate_columns"]]
    return {(table, c["name"]) for table, c in columns if c.get("unique")} | {
        (c["reference_table"], c["reference_column"])
        for _table, c in columns
        if c["type"] == "reference"
    }


def _generated(config: Mapping[str, Any], output: Mapping[str, Table]) -> Checks:
    keys, rows, schema = _Check(), _Check(), _Check()
    unique = _unique_keys(config)
    for table, name in sorted(unique):
        keys.read += len(output[table].rows)
        for i in i2_foreign_keys.unkeyed(output[table].rows, [name]):
            keys.add(f"{table}/{name}/{i}", "parent-key")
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
        _types(schema, table, [(c["name"], _field_type(c)) for c in columns], have)
        for column in columns:
            if column["type"] != "reference":
                continue
            name, key = column["name"], column["reference_column"]
            parents = output[column["reference_table"]].rows
            filled = sum(not i2_foreign_keys.blank(row[name]) for row in have.rows)
            keys.read += filled
            if not filled:
                keys.found[f"{table}/{name}/{_NOTHING}"] += 1
            for i, row in enumerate(have.rows):
                if i2_foreign_keys.blank(row[name]):  # joins nothing and could pass `check_fk`
                    keys.add(f"{table}/{name}/{i}", "empty")
            for violation in i2_foreign_keys.check_fk(
                "remap", table, [], [], parents, have.rows, [key], [name]
            ):
                keys.add(violation.coordinate, violation.kind)
    checks = {"i4": rows, "i5": schema}
    if unique:
        checks = {"i2": keys} | checks
    return {name: check.record() for name, check in checks.items()}


def _config(pipeline: Path) -> dict[str, Any]:
    return yaml.safe_load(pipeline.read_text(encoding="utf-8"))


def _unreadable(error: Exception) -> Checks:
    """A file or a result that cannot be read is one finding, named by the type of the error."""
    return {"files": {"read": 0, "found": {type(error).__name__: 1}}}


_UNREADABLE = (OSError, ValueError, KeyError, TypeError, csv.Error)


def check(
    pipeline: Path,
    mode: str,
    files: Mapping[str, str],
    tier: Path,
    folder: Path,
    envelope: object,
) -> tuple[Checks, dict[str, int]]:
    """The checks of one run's files, and the rows counted in each. `files` names each table's file
    in the run `folder`, and `tier` holds the sources."""
    try:
        config = _config(pipeline)
        names: Sequence[str] = [t["name"] for t in config["tables"]]
        output = _read_all(folder, files, names)
        counted = {name: len(table.rows) for name, table in output.items()}
        if mode != "mask":
            return _generated(config, output), counted
        reported = {t["name"]: t for t in envelope["result"]["tables"]}  # type: ignore[index]
        return _mask(config, _declared(config, tier), output, reported), counted
    except _UNREADABLE as error:
        return _unreadable(error), {}


def reported_rows(envelope: object, counted: Mapping[str, int]) -> dict[str, Any]:
    """The row counts a run published against the rows counted in its files: `tables[].rows` of the
    summary and `result.tables[].rows_out`. Every job of this harness is counted, also a streamed
    one, so a null is a finding here. A burst run's files are those of the serial run byte for
    byte, so it is held against the same counts."""
    check = _Check()
    try:
        summary = {t["name"]: t for t in envelope["tables"]}  # type: ignore[index]
        tables = {t["name"]: t for t in envelope["result"]["tables"]}  # type: ignore[index]
        for table, rows in counted.items():
            published = (
                ("reported-summary", summary[table]["rows"]),
                ("reported-rows", tables[table]["rows_out"]),
            )
            for kind, said in published:
                check.read += 1
                if type(said) is not int or said != rows:
                    check.add(f"{table}/-/-", kind)
            errors = tables[table]["row_errors"]
            if errors is not None and (type(errors) is not int or errors != 0):
                check.add(f"{table}/-/-", "reported-errors")
    except (KeyError, TypeError):
        return {"read": 0, "found": {_NOTHING: 1}}
    return check.record()


def text_check(
    pipeline: Path,
    mode: str,
    tier: Path,
    rows: Sequence[Mapping[object, object]],
    streams: Mapping[str, str],
    refusal: Collection[RefusalSet],
    key: str,
    limit: int,
) -> dict[str, Any]:
    """Search what one run left as text: its captured `streams` and its own library records (`rows`), for
    the key, the refused columns of the tiers and, for a mask run, the values its pipeline
    replaces."""
    check = _Check()
    try:
        config = _config(pipeline)
        sets = [*refusal]
        if mode == "mask":
            source = _declared(config, tier)
            values = {
                row[column]
                for table, columns in _rules(config).items()
                for column, rule in columns.items()
                if rule.strategy != "passthrough"
                for row in source[table].rows
            } - {None}
            if not values:
                return check.record()
            sets.append(RefusalSet.build(values))
    except _UNREADABLE as error:
        return {"read": 0, "found": {type(error).__name__: 1}}
    # A run that left no record has not been read: its absence must not count as clean.
    if not set(RECORD_SURFACES) <= {str(row.get("kind")) for row in rows}:
        return check.record()
    texts = [(name, name, text, _watch.COUNT_PATHS) for name, text in streams.items()]
    for row in rows:
        surface = RECORD_SURFACES.get(str(row.get("kind")), "library-record")
        texts.append(("stdout", surface, json.dumps(row), _watch.RECORD_COUNT_PATHS))
    for policy, surface, text, counts in texts:
        state = _watch.capture_state(policy, text, sets, key, limit, counts)
        check.read += bool(text)
        if state != _watch.KEPT:
            check.found[f"{surface}/{state}"] += 1
    return check.record()
