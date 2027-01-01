"""A linked job that writes through the sink and then fails: what is published, what is said and
what is left behind are the same as for the run that holds its tables."""

from __future__ import annotations

import errno
import json
import re
import tempfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pyarrow as pa
import pytest
import yaml
from click.testing import Result

from decoy import _atomic
from tests.e2e.delivery_sink._support import latest, run, run_flags, runs
from tests.e2e.run_stream._support import spy_sink
from tests.e2e.run_stream.test_linked_sink import _linked, _live, _resident, _sources
from tests.e2e.run_stream.test_sink_wiring import FORCE_OFF, posix
from tests.keyed_secret import secret_env

pytestmark = posix


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


def _tree(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


# Two stable absolute targets, the second replacement fails -------------------------------------


def _absolute(yml: Path, folder: Path) -> None:
    folder.mkdir(parents=True)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    for name in ("a", "b"):
        (folder / f"{name}.csv").write_text(f"old-{name}\n", encoding="utf-8")
        cfg["targets"][name]["path"] = str(folder / f"{name}.csv")
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def test_a_failed_second_replacement_of_absolute_targets_ends_as_the_held_run_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _atomic._publish
    ends = []
    for label in ("held", "sink"):
        yml = _linked(tmp_path / label)
        targets = tmp_path / label / "targets"
        _absolute(yml, targets)
        calls: list[str] = []

        def second_fails(
            tmp: str, path: Path, *args: object, _calls: list[str] = calls, _in: Path = targets
        ) -> object:
            if path.parent == _in.resolve():
                _calls.append(path.name)
                if len(_calls) == 2:
                    raise OSError(errno.EIO, "made to fail")
            return real(tmp, path, *args)

        with monkeypatch.context() as patched:
            patched.setattr(_atomic, "_publish", second_fails)
            spy = spy_sink(patched)
            result = (_resident if label == "held" else run)(yml)
        assert spy.sink_passed == [label == "sink"] and len(calls) == 2, result.output
        ends.append((result.exit_code, _tree(targets)))
    held, sink = ends
    assert held[0] != 0
    assert sink == held
    # the two files are replaced as one: both keep their old content and no stage is left beside
    assert sink[1] == {"a.csv": b"old-a\n", "b.csv": b"old-b\n"}


# A blocked run says the same thing on every surface ----------------------------------------------

_VARIES = re.compile(
    r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:?\d\d)?"  # times
    r"|\d{8}T\d{6}[0-9A-Za-z-]*"  # run ids
    r"|\b[0-9a-f]{8}-[0-9a-f-]{27}\b|\b[0-9a-f]{12,64}\b"  # ids and digests
    r"|\b\d+(\.\d+)?\s?(ms|s)\b"  # durations
)


def _plain(text: str, root: Path) -> str:
    text = _VARIES.sub("~", text.replace(str(root), "<root>"))
    # the Sink line says which way the tables went, which is what differs on purpose
    return "\n".join(line.rstrip() for line in text.splitlines() if "Sink" not in line)


def _comparable(value: object, root: Path) -> object:
    if isinstance(value, dict):
        return {
            k: _comparable(v, root)
            for k, v in value.items()
            if k != "sink" and not re.search(r"(_at|_ms|_s|_id|elapsed|duration|sha256)$", k)
        }
    if isinstance(value, list):
        return [_comparable(v, root) for v in value]
    return _plain(value, root) if isinstance(value, str) else value


def _records(project: Path) -> list[str]:
    found = (project / ".decoy" / "library" / "objects").rglob("*.json")
    return [p.read_text(encoding="utf-8") for p in sorted(found)]


def _plant(monkeypatch: pytest.MonkeyPatch, fault: str, arm: str) -> list[str]:
    """Break what the engine judges: in the held tables, or in the batches written."""
    planted: list[str] = []
    table, column = ("b", "a_id") if fault == "orphan" else ("a", "id")

    def broken(data: pa.Table | pa.RecordBatch) -> pa.Table | pa.RecordBatch:
        at = data.schema.get_field_index(column)
        values = data.column(column).to_pylist()
        if fault == "orphan":
            values[-1] = "PLANTED-ORPHAN"
        else:
            values[1] = values[0]
        planted.append(values[-1] if fault == "orphan" else values[0])
        return data.set_column(
            at, data.schema.field(at), pa.array(values, data.schema.field(at).type)
        )

    if arm == "held":
        from decoy_engine.execution.pipeline.post_scan import _gate

        real_resident = _gate.PostScanGate.run_resident

        def run_resident(self: object, outputs: dict, *args: object, **kwargs: object) -> None:
            real_resident(self, {**outputs, table: broken(outputs[table])}, *args, **kwargs)

        monkeypatch.setattr(_gate.PostScanGate, "run_resident", run_resident)
    else:
        from decoy_engine.validators import _sink as observers

        real_write = observers._ObservedStreamingSink.write_batches

        def changed(batches: Iterable[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
            for batch in batches:
                yield broken(batch)

        def write_batches(
            self: object, name: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
        ) -> None:
            real_write(self, name, changed(batches) if name == table else batches, schema=schema)

        monkeypatch.setattr(observers._ObservedStreamingSink, "write_batches", write_batches)
    return planted


def _said(
    base: Path, monkeypatch: pytest.MonkeyPatch, fault: str, arm: str, surface: str
) -> tuple[dict[str, object], list[str]]:
    """One blocked run over an earlier good one: its exit, outputs and every report."""
    yml = _linked(base)
    project = yml.parents[2]
    assert run(yml).exit_code == 0
    earlier = (_live("strict", yml), latest(project))
    before = set(_records(project))
    result_file = base / "result.json"
    call: Callable[..., Result] = {"terminal": run_flags, "json": run}[surface]
    with monkeypatch.context() as patched:  # the fault ends with this run
        planted = _plant(patched, fault, arm)
        if arm == "held":
            patched.setattr(FORCE_OFF, lambda ctx: "run.sink_unused.vault")
        result = call(yml, "--result", str(result_file))
    assert planted, "the fault was planted"
    assert (_live("strict", yml), latest(project)) == earlier
    new_records = [r for r in _records(project) if r not in before]
    texts = [result.output, result_file.read_text(encoding="utf-8"), *new_records]
    assert new_records
    said = {
        "exit": result.exit_code,
        "runs": len(runs(project)),
        "output": _comparable(json.loads(result.output[result.output.index("{") :]), base)
        if surface == "json"
        else _plain(result.output, base),
        "result_file": _comparable(json.loads(texts[1]), base),
        "evidence": sorted(
            json.dumps(_comparable(json.loads(r), base), sort_keys=True) for r in new_records
        ),
    }
    return said, [t for t in texts for value in planted if value in t]


@pytest.mark.parametrize("surface", ["terminal", "json"])
@pytest.mark.parametrize("fault", ["orphan", "duplicate"])
def test_a_blocked_run_reports_what_the_held_run_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str, surface: str
) -> None:
    held, held_shows = _said(tmp_path / "held", monkeypatch, fault, "held", surface)
    sink, sink_shows = _said(tmp_path / "sink", monkeypatch, fault, "sink", surface)

    assert held["exit"] == 4
    assert sink == held
    assert held_shows == sink_shows == [], "the planted value is on no surface"


# A disk that fills while the keys are kept ---------------------------------------------------


def test_a_full_disk_while_the_keys_are_kept_publishes_nothing_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.pipeline.post_scan import _written

    yml = _linked(tmp_path)
    project = yml.parents[2]
    assert run(yml).exit_code == 0
    earlier = (_live("strict", yml), latest(project), len(runs(project)))
    _sources(project, [f"n{i}" for i in range(25)])
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    real = _written.key_stager
    filled: list[int] = []

    def key_stager(*args: object) -> object:
        stager = real(*args)

        def full(*_: object) -> None:
            filled.append(1)
            raise OSError(errno.ENOSPC, "No space left on device")

        stager.add = full
        return stager

    monkeypatch.setattr(_written, "key_stager", key_stager)

    result = run(yml)

    assert filled and result.exit_code != 0, result.output
    assert (_live("strict", yml), latest(project), len(runs(project))) == earlier
    assert not list(project.rglob("._decoy*"))
    assert _tree(scratch) == {}
