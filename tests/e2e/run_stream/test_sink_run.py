"""S1b-2 SINK-COVERAGE, run shape (AT-S1e, h, m), per delivery kind.

Each cell that claims a streamed run first proves it: the `TargetSink` spy saw `write_batches`
for the tables and `run_pipeline` returned none of them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import mock

import pytest
import yaml
from click.testing import Result

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.e2e.delivery_sink._support import document, latest, run, runner, runs
from tests.e2e.run_stream._support import fk_build, install_probe, spy_sink
from tests.e2e.run_stream.test_sink_wiring import (
    FORCE_OFF,
    KINDS,
    _assert_streamed,
    _delivered,
    _fixture_run,
    _invoke,
    _project,
    _visible,
    posix,
)
from tests.keyed_secret import secret_env

pytestmark = posix


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


# AT-S1e: a relationship job keeps the sink off, and the arm is what keeps it clean -------------


def _fk_project(tmp_path: Path, *, text_keys: bool) -> Path:
    """The out-of-core parent and child job of the lazy suite, with relative targets in a project."""
    (tmp_path / "src").mkdir(parents=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    config, _ = fk_build(tmp_path / "src", text_keys=text_keys)(scratch)
    cfg = yaml.safe_load(config.read_text(encoding="utf-8"))
    for name, entry in cfg["targets"].items():
        entry["path"] = f"{name}.csv"
    root = tmp_path / "proj"
    (root / "pipelines" / "orders").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    yml = root / "pipelines" / "orders" / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def test_at_s1e_a_relationship_run_passes_no_sink_and_delivers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _fk_project(tmp_path, text_keys=True)
    spy = spy_sink(monkeypatch)
    result = run(yml)
    assert result.exit_code == 0, result.output
    assert spy.sink_passed == [False], "the gate applies, so run_pipeline got no sink"
    root = yml.parents[2]
    (folder,) = runs(root)
    assert sorted(p.name for p in folder.glob("*.csv")) == ["a.csv", "b.csv"]
    assert latest(root) == folder.name


def test_at_s1e_the_sink_on_the_same_job_is_withheld_by_the_post_scan_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cell (2) is the arm's mutation: with the sink forced on, no report comes back."""
    yml = _fk_project(tmp_path, text_keys=True)
    root = yml.parents[2]
    assert run(yml).exit_code == 0
    before = (runs(root), latest(root), _visible("strict", yml))
    spy = spy_sink(monkeypatch)
    with mock.patch(FORCE_OFF, return_value=None):
        result = run(yml)
    assert sorted(spy.streamed) == ["a", "b"] and spy.outputs == [[]]
    assert result.exit_code == 4, result.output
    assert latest(root) == before[1] and _visible("strict", yml) == before[2]


def test_at_s1e_an_orphan_in_the_masked_output_is_withheld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pyarrow as pa
    from decoy_engine.execution.pipeline.post_scan import _gate

    yml = _fk_project(tmp_path, text_keys=False)
    root = yml.parents[2]
    assert run(yml).exit_code == 0
    before = (runs(root), latest(root))
    real = _gate.PostScanGate.run_resident
    fired: list[int] = []

    def break_child_keys(
        self: _gate.PostScanGate, outputs: dict, *args: object, **kwargs: object
    ) -> None:
        child = outputs["b"]
        at = child.schema.get_field_index("a_id")
        field = child.schema.field("a_id")
        broken = child.set_column(at, field, pa.array(["no-parent"] * child.num_rows, field.type))
        fired.append(1)
        real(self, {**outputs, "b": broken}, *args, **kwargs)

    monkeypatch.setattr(_gate.PostScanGate, "run_resident", break_child_keys)
    spy = spy_sink(monkeypatch)
    result = run(yml)
    assert fired and spy.sink_passed == [False]
    assert result.exit_code == 4, result.output
    assert (runs(root), latest(root)) == before


# AT-S1h: an empty CSV source -------------------------------------------------------------------


@pytest.mark.parametrize("target", ["t.csv", "t.parquet"])
def test_at_s1h_an_empty_csv_source_delivers_a_header_and_no_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "s.csv").write_text("id,name\n", encoding="utf-8")
    source, cols = csv_source(data / "s.csv"), ["id", "name"]
    install_probe(monkeypatch, chunk_rows=50)
    spy = spy_sink(monkeypatch)
    root, yml = _fixture_run(tmp_path, "sink", source, cols, target)
    assert run(yml).exit_code == 0
    # An empty table is below the engine's chunk threshold: it comes back resident and goes
    # through `stage_resident`, which is the path that writes the header-only chunk.
    _assert_streamed(spy, ["t"], resident=True)
    with mock.patch(FORCE_OFF, return_value="run.sink_unused.vault"):
        root2, yml2 = _fixture_run(tmp_path, "plain", source, cols, target)
        assert run(yml2).exit_code == 0
    got = _delivered(root, target)
    assert got == _delivered(root2, target)
    if target == "t.csv":
        assert got.count(b"\n") == 1 and got.startswith(b'"id","name"')
    else:
        assert got[1] == []


# AT-S1m: two streamed tables, one with a name the report declines (a space: legal, not a bare word) ------------------------------

DECLINED = "sales west"


def _two_tables(tmp_path: Path, kind: str) -> Path:
    yml = _project(tmp_path, (DECLINED, "customers"), rows=7)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"][DECLINED]["path"] = "sales_west.csv"
    if kind == "pass_through":  # `exports/` is absent: the writer must make its parent
        cfg["targets"]["customers"]["path"] = "exports/customers.csv"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _envelope(result: Result) -> dict:
    return json.loads(result.output[result.output.index("{") :])


def _where(kind: str, yml: Path) -> Path:
    root = yml.parents[2]
    return root / "fixed" if kind == "fixed" else runs(root)[0]


def _relative_paths(kind: str, yml: Path, result: Result) -> dict[str, str]:
    folder = _where(kind, yml).resolve()
    return {
        t["name"]: str(Path(t["path"]).resolve().relative_to(folder))
        for t in _envelope(result)["tables"]
    }


@pytest.mark.parametrize("kind", KINDS)
def test_at_s1m_two_streamed_tables_are_delivered_and_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    base = _two_tables(tmp_path / "base", kind)
    with mock.patch(FORCE_OFF, return_value="run.sink_unused.vault"):
        resident = _invoke(kind, base, monkeypatch)
    assert resident.exit_code == 0, resident.output
    install_probe(monkeypatch, chunk_rows=2)
    spy = spy_sink(monkeypatch)
    yml = _two_tables(tmp_path / "sink", kind)
    result = _invoke(kind, yml, monkeypatch)
    _assert_streamed(spy, [DECLINED, "customers"])
    assert result.exit_code == 0, result.output
    doc = document(result)
    assert doc["delivery"]["outcome"] == "delivered"
    paths = _relative_paths(kind, yml, result)
    assert paths == _relative_paths(kind, base, resident) and len(paths) == 2
    assert all(Path(t["path"]).is_file() for t in _envelope(result)["tables"])
    declined = doc["tables"][0]
    assert (declined["outcome"], declined["rows_source"], declined["rows_out"]) == (
        "succeeded",
        "outputs",
        7,
    )
    root = yml.parents[2]
    if kind == "strict":
        (folder,) = runs(root)
        assert latest(root) == folder.name
        member_text = (folder / "_decoy_publication.json").read_text(encoding="utf-8")
        assert "sales_west.csv" in member_text and "customers.csv" in member_text
    if kind == "fixed":
        assert [p.name for p in (root / "fixed").iterdir() if p.name.startswith(".")] == []


@pytest.mark.parametrize("kind", KINDS)
def test_at_s1m_the_summary_counts_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    install_probe(monkeypatch, chunk_rows=2)
    spy = spy_sink(monkeypatch)
    yml = _two_tables(tmp_path, kind)
    if kind == "pass_through":
        from decoy.cli.io import _pointer

        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    args = ["--out-dir", str(yml.parents[2] / "fixed")] if kind == "fixed" else []
    result = runner.invoke(app, ["run", str(yml), *args])
    _assert_streamed(spy, [DECLINED, "customers"])
    assert result.exit_code == 0, result.output
    assert re.search(r"Files\W+2\b", result.output), result.output
