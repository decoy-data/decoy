"""`--result` beside `--sample` (SAMPLE SC2: AT-C11b).

The result file holds the run-result document only. It may never land on a declared output the
sample replaced, on the project's `out/`, on a record library or on a scratch output.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

from tests.e2e.sample._support import home_env, init_library, project, run, scratch_dirs

posix = pytest.mark.skipif(sys.platform == "win32", reason="symbolic links")
FIXED_ID = "20260101T000000000000Z-deadbeef"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_env(monkeypatch, tmp_path / "home")
    return tmp_path / "home"


def _sentinels(tmp_path: Path, root: Path) -> dict[str, Path]:
    external = tmp_path / "external-library"
    external.mkdir()
    found = {
        "parquet": tmp_path / "elsewhere" / "children_out.parquet",
        "quarantine": tmp_path / "elsewhere" / "q.jsonl",
        "latest": root / "out" / "pipeline" / "LATEST",
        "project library": root / ".decoy" / "keep.json",
        "external library": external / "keep.json",
    }
    for name, path in found.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"sentinel {name}".encode())
    return found


def _unchanged(found: dict[str, Path]) -> None:
    for name, path in found.items():
        assert path.read_bytes() == f"sentinel {name}".encode(), name


def test_a_disjoint_result_file_holds_a_cell_free_document(tmp_path: Path) -> None:
    root, yml = project(tmp_path, quarantine=True)
    init_library(root)
    found = _sentinels(tmp_path, root)
    target = tmp_path / "result.json"

    res = run(yml, "--sample", "5", "--result", str(target), "--json")

    assert res.exit_code == 0, res.output
    text = target.read_text(encoding="utf-8")
    assert json.loads(text)
    assert "example.com" not in text and "example.com" not in res.output  # no source cell
    _unchanged(found)
    assert len(scratch_dirs(root)) == 1


@pytest.mark.parametrize(
    "name", ["parquet", "quarantine", "latest", "project library", "external library"]
)
def test_a_result_aimed_at_a_protected_file_is_refused_before_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    root, yml = project(tmp_path, quarantine=True)
    init_library(root)
    found = _sentinels(tmp_path, root)
    monkeypatch.setenv("DECOY_LIBRARY", str(found["external library"].parent))

    with mock.patch("decoy_engine.run_pipeline") as engine:
        res = run(yml, "--sample", "5", "--result", str(found[name]), "--json")

    assert res.exit_code == 1, res.output
    assert "output_path_collision" in res.output
    assert not engine.called
    _unchanged(found)
    assert scratch_dirs(root) == []


def test_a_result_aimed_at_a_scratch_output_is_refused(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    aimed = root / ".decoy" / "scratch" / f"sample-{FIXED_ID}" / "parents.csv"

    with mock.patch("decoy.cli.run._flow.mint_invocation_id", return_value=FIXED_ID):
        res = run(yml, "--sample", "5", "--result", str(aimed), "--json")

    assert res.exit_code == 1, res.output
    assert not aimed.exists()
    assert scratch_dirs(root) == []


@pytest.mark.parametrize("name", ["parquet", "latest", "project library"])
def test_an_early_refusal_still_leaves_the_protected_files_alone(tmp_path: Path, name: str) -> None:
    root, yml = project(tmp_path)
    init_library(root)
    found = _sentinels(tmp_path, root)

    # `--notify` is refused with `--sample` before any scratch folder opens.
    res = run(
        yml,
        "--sample",
        "5",
        "--notify",
        "email:ops@example.com",
        "--result",
        str(found[name]),
        "--json",
    )

    assert res.exit_code == 1, res.output
    _unchanged(found)


def test_a_bad_notify_before_config_load_never_writes_the_file(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    found = _sentinels(tmp_path, root)

    res = run(yml, "--notify", "bogus:x", "--result", str(found["parquet"]), "--json")

    assert res.exit_code != 0, res.output
    _unchanged(found)


@posix
def test_the_writer_rechecks_the_destination_after_the_gate(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    found = _sentinels(tmp_path, root)
    harmless = tmp_path / "harmless"
    harmless.mkdir()
    link = tmp_path / "link"
    link.symlink_to(harmless)
    aimed = link / found["parquet"].name  # clear of every output while `link` points away

    from decoy.cli.run import _sample

    real = _sample.attach_request

    def swing(ctx):
        link.unlink()
        link.symlink_to(found["parquet"].parent)  # now it lands on the declared target
        real(ctx)

    with mock.patch.object(_sample, "attach_request", swing):
        res = run(yml, "--sample", "5", "--result", str(aimed), "--json")

    assert res.exit_code == 0, res.output
    body = json.loads(res.output[res.output.index("{") :])
    assert body["result_status"]["file"] == "failed"
    _unchanged(found)


def test_no_library_and_a_discarded_sample_keep_the_protection(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    init_library(root)
    found = _sentinels(tmp_path, root)
    inside = found["project library"]

    res = run(yml, "--sample", "5", "--no-library", "--result", str(inside), "--json")

    assert res.exit_code == 1, res.output
    _unchanged(found)
    assert scratch_dirs(root) == []
