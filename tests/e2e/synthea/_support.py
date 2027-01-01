"""Run `decoy` on the committed Synthea subset and check the run with the QA invariants.

A project is a fresh copy of `tests/fixtures/synthea_small/`; the fixture is never edited in place.
Every rule comes from `scripts/qa/invariants`, so this module holds none of its own: it maps the
fixture's configuration to rules, reads the files a run left, and calls the checkers. A failure names
a table, a column and a row, never a cell.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml
from decoy_engine.io import PANDAS_DEFAULT_NA_VALUES
from scripts.qa.corpus.synthea import REGISTRY
from scripts.qa.invariants import Rows, Violation, i1_leaks, i6_exit, i7_errors, with_nulls
from scripts.qa.matrix.checks import read_csv
from scripts.qa.prodsim._outputs import RECORD_SURFACES

from tests.e2e.f31_canary._harness import make_root, run_command
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF
from tests.node_opt_in import OPT_IN
from tests.run_outputs import latest_output

SMALL = Path(__file__).resolve().parents[2] / "fixtures" / "synthea_small"
TABLES = tuple(table.name for table in REGISTRY)
MASK: dict[str, Any] = yaml.safe_load((SMALL / "mask.yaml").read_text(encoding="utf-8"))
OTHER_SECRET = b"decoy-test-only-another-key-0032".hex()
# On, the runs use the default native route and need the companion, as a user's install has. Off,
# they pass `--no-native`, because CI and the ordinary node environments have no companion.
NATIVE = os.environ.get(OPT_IN) == "1"
NATIVE_ARGS = () if NATIVE else ("--no-native",)
# The words that the CSV reader takes for an empty cell, the engine's own list.
READER_WORDS = frozenset(PANDAS_DEFAULT_NA_VALUES) - {""}

Data = dict[str, Rows]


def rows(blob: bytes) -> Rows:
    """The rows of one CSV file, with an empty cell read as null."""
    return with_nulls(read_csv(blob))


def header(blob: bytes) -> list[str]:
    """The column names, which a table with no rows has too."""
    return next(csv.reader(blob.decode("utf-8").splitlines()))


# What the committed configuration promises for each column, whatever a test's own copy says.
RULES = {t["name"]: {c["name"]: i1_leaks.rule_of(c) for c in t["columns"]} for t in MASK["tables"]}


@dataclass(frozen=True)
class MaskRun:
    """One finished `decoy run` and the input files as they were before it started."""

    project: Path
    code: int
    inputs: dict[str, bytes] = field(repr=False)
    stdout: str = field(repr=False)
    stderr: str = field(repr=False)

    @cached_property
    def envelope(self) -> dict[str, Any]:
        return json.loads(self.stdout)

    @cached_property
    def source(self) -> Data:
        return {t: rows(self.inputs[f"{t}.csv"]) for t in TABLES}

    @cached_property
    def files(self) -> dict[str, bytes]:
        """Every file below the run's data folder, by its path in that folder."""
        folder = latest_output(self.project, "masked")
        found = (p for p in sorted(folder.rglob("*")) if p.is_file())
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in found}

    @cached_property
    def output(self) -> Data:
        names = sorted(self.files)
        assert names == sorted(f"{t}.csv" for t in TABLES)
        return {t: rows(self.files[f"{t}.csv"]) for t in TABLES}

    @cached_property
    def records(self) -> dict[str, str]:
        """The library records of the run, by kind."""
        found = {}
        for path in (self.project / ".decoy/library/objects").rglob("*.json"):
            text = path.read_text(encoding="utf-8")
            kind = json.loads(text)["kind"]
            assert kind not in found, f"two {kind} records"
            found[kind] = text
        return found


def new_project(root: Path, *names: str) -> Path:
    """A project below `root` holding copies of the named fixture files."""
    project = make_root(root) / "proj"
    for name in names:
        shutil.copy(SMALL / name, project)
    (project / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    return project


def mask_run(
    root: Path,
    *,
    secret: str = TEST_MASK_SECRET,
    edit: Callable[[Path], None] | None = None,
) -> MaskRun:
    """Mask the subset in a new project below `root`. `edit` may change the project copy first."""
    project = new_project(root, *(path.name for path in SMALL.glob("*.csv")), "mask.yaml")
    if edit is not None:
        edit(project)
    argv = ["run", "mask.yaml", "--json", "--mask-secret", TEST_MASK_SECRET_REF]
    run = run_command([*argv, *NATIVE_ARGS], root, {TEST_MASK_SECRET_ENV: secret})
    inputs = {n.removeprefix("proj/"): b for n, b in run.before.items() if n.startswith("proj/")}
    now = {n: (project / n).read_bytes() for n in inputs if (project / n).is_file()}
    changed = [n for n, b in inputs.items() if now.get(n) != b]
    assert changed == []  # a run never writes to its sources or its configuration
    return MaskRun(project, run.returncode, inputs, run.stdout.decode(), run.stderr.decode())


def assert_succeeded(run: MaskRun) -> None:
    """I6, and a result document that says the same."""
    verdict = i6_exit.classify(run.code, run.stdout, run.stderr, json_text=run.stdout)
    assert (verdict.kind, verdict.finding) == ("ok", False)
    result = run.envelope["result"]
    assert (result["status"], result["exit_code"]) == ("succeeded", 0)
    assert type(result["exit_code"]) is int


def cell_leaks(source: Data, output: Data) -> list[Violation]:
    """I1 over every table, by the committed configuration."""
    forbidden = i1_leaks.originals(source)
    return [
        v
        for t in TABLES
        for v in i1_leaks.check_cells(t, RULES[t], source[t], output[t], forbidden=forbidden)
    ]


def changed_cells(source: Data, output: Data) -> list[str]:
    """Kept cells that are not the source's, by the committed configuration."""
    return [
        cell
        for t in TABLES
        for cell in i1_leaks.changed_cells(t, RULES[t], source[t], output[t], READER_WORDS)
    ]


def erased_cells(
    source: Data, output: Data, rules: Mapping[str, Mapping[str, i1_leaks.Rule]] = RULES
) -> list[str]:
    """Replaced cells that had a value and came out null. I1 lets them pass: they leak nothing."""
    return [
        cell
        for table in TABLES
        for cell in i1_leaks.erased_cells(table, rules[table], source[table], output[table])
    ]


def replaced_values(source: Data) -> set[object]:
    """Every distinct non-null source value of a column that the configuration replaces."""
    replaced = [(t, c) for t in TABLES for c, r in RULES[t].items() if r.strategy != "passthrough"]
    return {row[c] for t, c in replaced for row in source[t]} - {None}


def capture_leaks(run: MaskRun, values: set[object]) -> list[Violation]:
    """Sweep stdout with the `--json` result, stderr and both library records for `values`.
    Raises `NothingRead` when there is nothing to look for."""
    kinds = set(run.records)
    assert kinds == set(RECORD_SURFACES)
    texts = {"stdout": run.stdout, "stderr": run.stderr}
    texts |= {surface: run.records[kind] for kind, surface in RECORD_SURFACES.items()}
    return i7_errors.check_text(texts, [], None, values)
