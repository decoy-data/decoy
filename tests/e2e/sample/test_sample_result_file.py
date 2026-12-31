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
FIXED_ID = "5b0c2f7a-8d14-4c3e-9a6b-2f1e0d9c8b7a"  # an invocation id is a UUID4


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

    assert res.exit_code == 2, res.output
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


# --- the allowlist: a sample's --result may only create a file or replace a previous result ---


def test_an_early_refusal_never_replaces_the_library_index(tmp_path: Path) -> None:
    from tests.e2e.sample._support import rewrite

    root, yml = project(tmp_path)
    init_library(root)
    index = root / ".decoy" / "library" / "index.sqlite"
    assert index.is_file()
    before = index.read_bytes()
    # A generate-only pipeline is refused before any scratch folder opens.
    rewrite(
        yml,
        sources={},
        tables=[
            {
                "name": "gen",
                "row_count": 5,
                "generate_columns": [{"name": "k", "type": "sequence", "start": 1, "step": 1}],
            }
        ],
        targets={"gen": {"type": "file", "format": "csv", "path": "gen.csv"}},
        relationships=[],
    )

    res = run(yml, "--sample", "5", "--no-library", "--result", str(index), "--json")

    assert res.exit_code == 1, res.output
    assert index.read_bytes() == before


def test_a_local_database_target_is_never_replaced_by_the_result(tmp_path: Path) -> None:
    from tests.e2e.sample._support import rewrite

    _root, yml = project(tmp_path)
    database = tmp_path / "declared.duckdb"
    database.write_bytes(b"duckdb sentinel")
    import yaml

    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["parents"] = {"type": "database", "connection": str(database), "table": "p"}
    rewrite(yml, targets=cfg["targets"])

    res = run(yml, "--sample", "5", "--result", str(database), "--json")

    assert database.read_bytes() == b"duckdb sentinel", res.output[-400:]
    assert res.exit_code != 0 or '"file": "failed"' in res.output


def test_a_previous_result_file_is_replaced(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    target = tmp_path / "result.json"

    assert run(yml, "--sample", "5", "--result", str(target), "--json").exit_code == 0
    first = target.read_text(encoding="utf-8")
    again = run(yml, "--sample", "5", "--result", str(target), "--json")

    assert again.exit_code == 0, again.output
    assert json.loads(target.read_text(encoding="utf-8"))["schema"].startswith("decoy-run-result/")
    assert first  # the first run wrote a document the second could replace


def test_an_unrelated_json_file_is_refused(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    other = tmp_path / "other.json"
    other.write_text('{"a": 1}', encoding="utf-8")

    res = run(yml, "--sample", "5", "--result", str(other), "--json")

    assert res.exit_code == 1, res.output
    assert other.read_text(encoding="utf-8") == '{"a": 1}'
    assert scratch_dirs(root) == []


@posix
def test_a_link_or_a_folder_as_the_result_is_refused(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    folder = tmp_path / "a_folder"
    folder.mkdir()
    previous = tmp_path / "prev.json"
    assert run(yml, "--sample", "5", "--result", str(previous), "--json").exit_code == 0
    link = tmp_path / "link.json"
    link.symlink_to(previous)

    for aimed in (folder, link):
        res = run(yml, "--sample", "5", "--result", str(aimed), "--json")
        assert res.exit_code == 1, res.output
    assert link.is_symlink() and folder.is_dir()


# --- ownership is the file's first bytes: nothing is parsed ---------------------------------

OURS = b'{\n  "schema": "decoy-run-result/'


def _replaced(tmp_path: Path, content_writer) -> tuple[Path, object]:
    _root, yml = project(tmp_path)
    target = tmp_path / "previous.json"
    content_writer(target)
    return target, run(yml, "--sample", "5", "--result", str(target), "--json")


def test_a_file_with_our_prefix_is_ours_even_if_it_is_not_valid_json(tmp_path: Path) -> None:
    # Safe to replace: only the result writer emits this prefix, so the file is a past result.
    target, res = _replaced(tmp_path, lambda p: p.write_bytes(OURS + b'v1",\n  "x": NaN\n}'))

    assert res.exit_code == 0, res.output
    assert json.loads(target.read_text(encoding="utf-8"))["schema"].startswith("decoy-run-result/")


def test_a_nan_file_without_our_prefix_is_refused(tmp_path: Path) -> None:
    raw = b'{"schema":"decoy-run-result/v1","x":NaN}'
    target, res = _replaced(tmp_path, lambda p: p.write_bytes(raw))

    assert res.exit_code == 1, res.output
    assert target.read_bytes() == raw


def test_a_deeply_nested_previous_result_is_replaced(tmp_path: Path) -> None:
    nested = OURS + b'v1",\n  "x": ' + b"[" * 100_000 + b"]" * 100_000 + b"\n}"
    target, res = _replaced(tmp_path, lambda p: p.write_bytes(nested))

    assert res.exit_code == 0, res.output
    assert json.loads(target.read_text(encoding="utf-8"))["schema"].startswith("decoy-run-result/")


def _sparse_big(path: Path) -> None:
    with path.open("wb") as handle:
        handle.write(OURS + b'v1"')
        handle.seek(70 * 1024 * 1024)  # a hole: no real disk is used
        handle.write(b"}")


def test_a_previous_result_over_64_mib_is_replaced(tmp_path: Path) -> None:
    target, res = _replaced(tmp_path, _sparse_big)

    assert res.exit_code == 0, res.output
    assert target.stat().st_size < 10 * 1024 * 1024


def test_a_result_under_a_regular_file_is_refused(tmp_path: Path) -> None:
    # `file.json/child.json` cannot be written; the run must refuse it, not exit 0 without it.
    root, yml = project(tmp_path)
    parent = tmp_path / "file.json"
    parent.write_text('{"a": 1}', encoding="utf-8")

    res = run(yml, "--sample", "5", "--result", str(parent / "child.json"), "--json")

    assert res.exit_code == 1, res.output
    assert parent.read_text(encoding="utf-8") == '{"a": 1}'
    assert scratch_dirs(root) == []
