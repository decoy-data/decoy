"""The output checks of prod-sim over real runs of its own pipelines on the committed subset.

A clean run has no finding, so the nightly does not fail on a right output, and each defect planted
in a copy of that output is found.
"""

from __future__ import annotations

import csv
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from decoy_engine.io import PANDAS_DEFAULT_NA_VALUES
from scripts.qa.invariants import i1_leaks, with_nulls
from scripts.qa.matrix.checks import read_csv
from scripts.qa.prodsim import _judge, _outputs, _watch
from scripts.qa.sweep import RefusalSet

from tests.e2e.f31_canary._harness import run_command
from tests.e2e.synthea._support import NATIVE_ARGS, SMALL, new_project
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF

JOBS = Path(__file__).resolve().parents[3] / "docs/qa/prodsim"
MASTER_KEY = "5a" * 32  # fixed and obviously fake
MASK_PIPELINES = ("mask-table.yaml", "mask-linked.yaml", "mask-dates.yaml")


@dataclass(frozen=True)
class Run:
    pipeline: Path
    mode: str
    folder: Path
    stdout: str = field(repr=False)
    stderr: str = field(repr=False)
    library: tuple[dict[str, Any], ...] = field(repr=False)
    key: str = field(repr=False)

    @property
    def envelope(self) -> dict[str, Any]:
        return json.loads(self.stdout)

    def checks(self, folder: Path | None = None) -> _outputs.Checks:
        files = _judge._target_files(self.pipeline)
        folder = folder or self.folder
        found, counted = _outputs.check(
            self.pipeline, self.mode, files, SMALL, folder, self.envelope
        )
        rows = list(self.library)
        streams = {"stdout": self.stdout, "stderr": self.stderr}
        refusal = [RefusalSet.build(_watch.source_values(SMALL))]
        text = _outputs.text_check(
            self.pipeline, self.mode, SMALL, rows, streams, refusal, self.key, 1 << 24
        )
        return found | {
            "i1-text": text,
            "i4-reported": _outputs.reported_rows(self.envelope, counted),
        }


def run_pipeline(root: Path, name: str, mode: str, *args: str) -> Run:
    project = new_project(root, *(path.name for path in SMALL.glob("*.csv")))
    shutil.copy(JOBS / name, project)
    argv = ["run", name, "--json", "--mode", mode]
    if mode == "mask":
        argv += ["--mask-secret", TEST_MASK_SECRET_REF]
    else:
        argv += ["--master-key", MASTER_KEY, "--key-label", "prodsim"]
    done = run_command([*argv, *args, *NATIVE_ARGS], root, {TEST_MASK_SECRET_ENV: TEST_MASK_SECRET})
    assert done.returncode == 0
    envelope = json.loads(done.stdout)
    objects = (project / ".decoy/library/objects").rglob("*.json")
    return Run(
        JOBS / name,
        mode,
        Path(envelope["output_dir"]),
        done.stdout.decode(),
        done.stderr.decode(),
        tuple(json.loads(path.read_text(encoding="utf-8")) for path in objects),
        TEST_MASK_SECRET if mode == "mask" else MASTER_KEY,
    )


@pytest.fixture(scope="module", params=MASK_PIPELINES)
def masked(request, tmp_path_factory) -> Run:
    return run_pipeline(tmp_path_factory.mktemp("mask"), request.param, "mask")


def found(checks: _outputs.Checks) -> dict[str, Any]:
    return {name: check["found"] for name, check in checks.items() if check["found"]}


def test_a_mask_run_passes_every_check(masked):
    checks = masked.checks()
    assert found(checks) == {}
    linked = masked.pipeline.name != "mask-table.yaml"
    assert set(checks) == {"i1", "i1-text", "i4", "i4-reported", "i5"} | (
        {"i2"} if linked else set()
    )
    assert all(check["read"] > 0 for check in checks.values())


def test_a_chunked_run_counts_every_row_it_reports(tmp_path):
    """A streamed table is counted by what writes it, so no count of a job is null."""
    run = run_pipeline(tmp_path, "mask-table.yaml", "mask", "--chunked")
    assert found(run.checks()) == {}


def test_a_generate_run_passes_every_check(tmp_path):
    checks = run_pipeline(tmp_path, "generate-s.yaml", "generate").checks()
    assert found(checks) == {}
    assert set(checks) == {"i1-text", "i2", "i4", "i4-reported", "i5"}


@pytest.fixture(scope="module")
def linked(tmp_path_factory) -> Run:
    return run_pipeline(tmp_path_factory.mktemp("linked"), "mask-linked.yaml", "mask")


def planted(linked: Run, tmp_path: Path, edit) -> dict[str, Any]:
    """The findings after `edit` changed the lines of `observations.csv` in a copy of the output."""
    folder = Path(shutil.copytree(linked.folder, tmp_path / "copy"))
    path = folder / "observations.csv"
    with path.open(encoding="utf-8", newline="") as lines:
        rows = list(csv.reader(lines))
    edit(rows)
    with path.open("w", encoding="utf-8", newline="") as out:
        csv.writer(out, lineterminator="\n").writerows(rows)
    return found(linked.checks(folder))


def test_a_leaked_cell_is_found(linked, tmp_path):
    with (SMALL / "observations.csv").open(encoding="utf-8", newline="") as lines:
        source = list(csv.reader(lines))

    def leak(rows: list[list[str]]) -> None:
        at = rows[0].index("PATIENT")
        rows[1][at] = source[1][at]

    assert planted(linked, tmp_path, leak)["i1"] == {"observations/PATIENT/same-row": 1}


def test_a_swapped_key_is_found(linked, tmp_path):
    def swap(rows: list[list[str]]) -> None:
        at = rows[0].index("PATIENT")
        other = next(row for row in rows[2:] if row[at] != rows[1][at])
        rows[1][at], other[at] = other[at], rows[1][at]

    assert planted(linked, tmp_path, swap)["i2"] == {"observations/PATIENT/wrong-parent": 2}


def test_a_lost_row_is_found(linked, tmp_path):
    assert "observations/-/row-loss" in planted(linked, tmp_path, lambda rows: rows.pop())["i4"]


def test_a_renamed_column_is_found(linked, tmp_path):
    def rename(rows: list[list[str]]) -> None:
        rows[0][rows[0].index("CODE")] = "KODE"

    assert planted(linked, tmp_path, rename)["i5"] == {"observations/-/names": 1}


def test_a_changed_kept_cell_is_found(linked, tmp_path):
    def change(rows: list[list[str]]) -> None:
        rows[1][rows[0].index("CODE")] = "0" + rows[1][rows[0].index("CODE")]

    assert planted(linked, tmp_path, change)["i1"] == {"observations/CODE/changed": 1}


def test_an_original_id_in_another_case_is_found(linked, tmp_path):
    with (SMALL / "patients.csv").open(encoding="utf-8", newline="") as lines:
        original = next(csv.DictReader(lines))["Id"]

    def leak(rows: list[list[str]]) -> None:
        rows[1][rows[0].index("DESCRIPTION")] = original
        rows[2][rows[0].index("PATIENT")] = original.upper()

    assert planted(linked, tmp_path, leak)["i1"] == {
        "observations/DESCRIPTION/changed": 1,
        "observations/PATIENT/same-row": 1,
    }


# The words that a CSV reader takes for an empty cell, but for the empty field itself.
WORDS = tuple(word for word in PANDAS_DEFAULT_NA_VALUES if word)
KEPT_WORDS = """version: 2
global_settings: {seed: 7}
sources:
  t: {type: file, format: csv, has_header: true, path: ./t.csv}
tables:
  - name: t
    columns:
      - {name: id, strategy: hash, namespace: ids}
      - {name: note, strategy: passthrough}
targets:
  t: {type: file, format: csv, path: ./t.csv}
"""


def diagnosis(done) -> str:
    """What a test may say about a run that failed: its output can hold a value or the key."""
    return f"the run exited {done.returncode}"


def test_the_diagnostic_of_a_failed_run_holds_nothing_the_run_printed():
    done = SimpleNamespace(returncode=3, stdout=b"qa-sentinel", stderr=b"qa-sentinel")
    assert diagnosis(done) == "the run exited 3"


@pytest.fixture(scope="module")
def words(tmp_path_factory) -> tuple[list[dict], list[dict]]:
    """The source and output rows of a run whose kept column, with no type, holds the words."""
    root = tmp_path_factory.mktemp("words")
    project = new_project(root)
    rows = "".join(f"k{i},{word}\n" for i, word in enumerate(WORDS))
    (project / "t.csv").write_text("id,note\n" + rows, encoding="utf-8")
    (project / "p.yaml").write_text(KEPT_WORDS, encoding="utf-8")
    argv = ["run", "p.yaml", "--json", "--mask-secret", TEST_MASK_SECRET_REF, *NATIVE_ARGS]
    done = run_command(argv, root, {TEST_MASK_SECRET_ENV: TEST_MASK_SECRET})
    if done.returncode != 0:  # not an assert: a run that fails must not read as the expected one
        pytest.fail(diagnosis(done))
    written = Path(json.loads(done.stdout)["output_dir"]) / "t.csv"
    source, output = (
        with_nulls(read_csv(path.read_bytes())) for path in (project / "t.csv", written)
    )
    if not len(source) == len(output) == len(WORDS):
        pytest.fail(f"{len(source)} rows in, {len(output)} out, {len(WORDS)} words")
    return source, output


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="a CSV column with no declared type reads these words as empty "
    "(docs/guides/decoy-language/02-masking.md); whether a kept column keeps them is not decided",
)
def test_a_kept_column_keeps_a_word_for_no_value(words):
    rules = {"note": i1_leaks.Rule("passthrough")}
    changed = i1_leaks.changed_cells("t", rules, *words)
    assert changed == []
