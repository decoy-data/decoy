"""`decoy run` generates a set of tables with the shape of the Synthea subset.

`generate.yaml` declares the subset's tables, columns and row counts, and one `reference` column
for each of its foreign keys. The module generates twice with one master key, each in a project that
holds no source data, and reads both runs with the QA invariants.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.qa.corpus.synthea import REGISTRY
from scripts.qa.invariants import Violation, i2_foreign_keys, i3_repeat, i4_rows, i5_schema
from scripts.qa.invariants.i5_schema import kind_of

from tests.e2e.f31_canary._harness import run_command
from tests.e2e.synthea._support import (
    NATIVE,
    NATIVE_ARGS,
    SMALL,
    TABLES,
    assert_succeeded,
    header,
    new_project,
    rows,
)
from tests.node_opt_in import OPT_IN
from tests.run_outputs import latest_output

CONFIG: dict[str, Any] = yaml.safe_load((SMALL / "generate.yaml").read_text(encoding="utf-8"))
MASTER_KEY = "5a" * 32  # fixed and obviously fake
OTHER_MASTER_KEY = "a5" * 32
SOURCE = {t: (SMALL / f"{t}.csv").read_bytes() for t in TABLES}


@dataclass(frozen=True)
class GenerateRun:
    project: Path
    code: int
    stdout: str = field(repr=False)
    stderr: str = field(repr=False)

    @cached_property
    def envelope(self) -> dict[str, Any]:
        return json.loads(self.stdout)

    @property
    def result(self) -> dict[str, Any]:
        return self.envelope["result"]

    @cached_property
    def files(self) -> dict[str, bytes]:
        folder = latest_output(self.project, "generated")
        return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}

    @cached_property
    def output(self) -> dict[str, Any]:
        return {t: rows(self.files[f"{t}.csv"]) for t in TABLES}


def generate(root: Path, *, key: str = MASTER_KEY, config: dict[str, Any] | None = None):
    project = new_project(root, "generate.yaml")
    if config is not None:
        (project / "generate.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    argv = ["run", "generate.yaml", "--json", "--master-key", key, "--key-label", "synthea_t"]
    run = run_command([*argv, *NATIVE_ARGS], root)
    return GenerateRun(project, run.returncode, run.stdout.decode(), run.stderr.decode())


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> GenerateRun:
    return generate(tmp_path_factory.mktemp("base"))


@pytest.fixture(scope="module")
def again(tmp_path_factory) -> GenerateRun:
    return generate(tmp_path_factory.mktemp("again"))


def orphan_keys(output: dict[str, Any]) -> list[Violation]:
    """Each generated foreign key of the subset's registry against its generated parent."""
    return [
        violation
        for table in REGISTRY
        for key in table.foreign_keys
        for violation in i2_foreign_keys.check_fk(
            "remap", table.name, [], [], output[key.parent], output[table.name], ["Id"],
            [key.column],
        )
    ]  # fmt: skip


def test_the_run_succeeds_and_says_so(base):
    assert_succeeded(base)


def test_tables_columns_and_types_match_the_subset(base):
    assert set(base.files) == {f"{t}.csv" for t in TABLES}
    for table in TABLES:
        want, have = (
            [(name, kind_of([row[name] for row in rows(blob)])) for name in header(blob)]
            for blob in (SOURCE[table], base.files[f"{table}.csv"])
        )
        found = i5_schema.check_schema(table, want, have)
        assert found == []


def test_each_table_has_the_subsets_row_count(base):
    for table in TABLES:
        found = i4_rows.check_generate(table, len(base.output[table]), len(rows(SOURCE[table])))
        assert found == []


def test_every_generated_child_key_is_in_its_generated_parent(base):
    found = orphan_keys(base.output)
    assert found == []
    for table in REGISTRY:  # an all-null key column would join nothing and still pass
        for key in table.foreign_keys:
            if base.output[table.name]:
                filled = all(row[key.column] for row in base.output[table.name])
                assert filled, f"{table.name}.{key.column}"


def test_the_same_master_key_gives_the_same_files(base, again):
    assert base.result["invocation_id"] != again.result["invocation_id"]
    changed_files = i3_repeat.compare(base.files, again.files)
    assert changed_files == []
    changed_fields = i3_repeat.compare_results(base.envelope, again.envelope)
    assert changed_fields == []
    assert base.result["route"]["execution_mode"] == "full_frame"


def test_another_master_key_gives_other_ids(base, tmp_path):
    run = generate(tmp_path, key=OTHER_MASTER_KEY)
    code = run.code
    assert code == 0
    ours, theirs = ({row["Id"] for row in r.output["patients"]} - {None} for r in (base, run))
    count = len(rows(SOURCE["patients"]))
    assert (len(ours), len(theirs)) == (count, count)
    shared = len(ours & theirs)
    assert shared == 0


def test_a_dropped_foreign_key_is_found(tmp_path):
    config = copy.deepcopy(CONFIG)
    (table,) = (t for t in config["tables"] if t["name"] == "encounters")
    at = [c["name"] for c in table["generate_columns"]].index("PATIENT")
    table["generate_columns"][at] = {"name": "PATIENT", "type": "faker", "faker_type": "uuid4"}
    run = generate(tmp_path, config=config)
    code = run.code
    assert code == 0
    found = {(v.coordinate, v.kind) for v in orphan_keys(run.output)}
    count = len(run.output["encounters"])
    assert count and found == {(f"encounters/PATIENT/{i}", "orphan") for i in range(count)}


@pytest.mark.skipif(not NATIVE, reason=f"needs the native companion: set {OPT_IN}=1 to run it")
def test_no_compiled_kernel_ran(base):
    # Of the generate column types only `windowed_date` uses a compiled kernel, and no table here
    # has one.
    route = base.result["route"]
    assert "compiled_kernel_ran" in route, "the pinned engine does not report compiled_kernel_ran"
    assert route["compiled_kernel_ran"] is False
