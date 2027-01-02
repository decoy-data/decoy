"""`decoy run --sample N` end to end (SAMPLE SC2): rows, placement, records, cleanup, refusals.

AT-C4a, AT-C6, AT-C6c, AT-C7, AT-C8, AT-C11, AT-C12, AT-C13 and AT-C14.
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml

from tests.e2e.sample._support import (
from tests.run_outputs import quarantine_summary
    SUFFIX,
    head_ids,
    home_env,
    init_library,
    project,
    run,
    scratch_dirs,
    single_table,
    snapshot,
)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_env(monkeypatch, tmp_path / "home")
    return tmp_path / "home"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _quarantining(run_pipeline):
    """`run_pipeline` that leaves one quarantined row in the slot the CLI placed."""

    def wrapped(config, *args, **kwargs):
        result = run_pipeline(config, *args, **kwargs)
        slot = kwargs.get("quarantine_path")
        if slot:
            Path(slot).write_bytes(b'{"row": 1}\n')
            result.quality_metrics["quarantine"] = quarantine_summary(config, 1)
        return result

    return wrapped


# --- AT-C4a: the head rows, and the parents they need ----------------------------------------


def test_at_c4a_a_sample_keeps_the_head_rows_and_their_parents(tmp_path: Path) -> None:
    root, yml = project(tmp_path)

    res = run(yml, "--sample", "5")

    assert res.exit_code == 0, res.output
    (folder,) = scratch_dirs(root)
    assert not (tmp_path / "elsewhere" / "children_out.parquet").exists()  # lands in scratch
    kept = pd.read_parquet(folder / "children.parquet")
    assert [int(v) for v in kept["oid"]] == [1, 2, 3, 4, 5]  # input order, exactly N
    parents = pd.read_csv(folder / "parents.csv")
    # Keys are hashed alike on both sides, so containment is checked on the hashed values. Child
    # rows 1..5 point at five different parents, and every one of them must be in scratch.
    assert len(set(kept["cid"])) == 5
    assert set(kept["cid"].astype(str)) <= set(parents["id"].astype(str))
    assert len(parents) < 12  # a sample, not the whole parent table


# --- AT-C14: each format keeps exactly N head rows -------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "pipe", "parquet", "fixed_width"])
def test_at_c14_each_format_gives_n_known_head_rows(tmp_path: Path, fmt: str) -> None:
    root, yml = single_table(tmp_path, fmt)

    res = run(yml, "--sample", "4")

    assert res.exit_code == 0, res.output
    (folder,) = scratch_dirs(root)
    out = folder / f"people{SUFFIX[fmt]}"
    assert out.is_file(), sorted(p.name for p in folder.iterdir())
    assert head_ids(out, fmt) == [1, 2, 3, 4]
    assert not (root / f"people_out{SUFFIX[fmt]}").exists()


# --- AT-C6: nothing outside scratch changes --------------------------------------------------


def _sentinels(tmp_path: Path, root: Path) -> dict[Path, bytes]:
    found = {
        tmp_path / "elsewhere" / "children_out.parquet": b"keep parquet",
        tmp_path / "elsewhere" / "q.jsonl": b"keep quarantine",
        root / "out" / "pipeline" / "LATEST": b"keep latest",
        root / "parents_out.csv": b"keep relative",
    }
    for path, data in found.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return found


@pytest.mark.parametrize("outcome", ["success", "orphan"])
def test_at_c6_a_sample_changes_nothing_outside_scratch(tmp_path: Path, outcome: str) -> None:
    root, yml = project(tmp_path, quarantine=True)
    if outcome == "orphan":
        children = pd.read_csv(root / "children.csv")
        children.loc[0, "cid"] = 999  # no such parent, and orphan_policy is `fail`
        children.to_csv(root / "children.csv", index=False)
    planted = _sentinels(tmp_path, root)
    init_library(root)
    scratch_root = root / ".decoy" / "scratch"
    before = snapshot(root, tmp_path / "elsewhere", skip=scratch_root)

    import decoy_engine

    with mock.patch("decoy_engine.run_pipeline", _quarantining(decoy_engine.run_pipeline)):
        res = run(yml, "--sample", "5")

    assert snapshot(root, tmp_path / "elsewhere", skip=scratch_root) == before
    for path, data in planted.items():
        assert path.read_bytes() == data
    if outcome == "success":
        assert res.exit_code == 0, res.output
        (folder,) = scratch_dirs(root)
        assert (folder / "quarantine.jsonl").read_bytes() == b'{"row": 1}\n'
        assert sorted(p.name for p in folder.iterdir()) == [
            "children.parquet",
            "expires-at",  # the scratch lifecycle's own TTL record (library/_scratch.py)
            "parents.csv",
            "quarantine.jsonl",
        ]
    else:
        assert res.exit_code != 0, res.output
        assert scratch_dirs(root) == []


def test_at_c6_a_fresh_project_adds_only_what_the_library_api_adds(tmp_path: Path) -> None:
    root, yml = project(tmp_path / "run")
    control, _yml = project(tmp_path / "control")
    init_library(control, opens=1)  # a first use opens the library once

    assert run(yml, "--sample", "5").exit_code == 0

    def layout(folder: Path) -> list[str]:
        scratch = folder / ".decoy" / "scratch"
        return sorted(
            str(p.relative_to(folder)) for p in folder.rglob("*") if scratch not in p.parents
        )

    # Beside the control, the run added only what lives inside the sample's own scratch folder.
    assert layout(root) == layout(control)
    assert len(scratch_dirs(root)) == 1


# --- AT-C6c: no records -----------------------------------------------------------------------


def test_at_c6c_a_sample_stores_no_record_and_moves_no_latest(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    latest = root / "out" / "pipeline" / "LATEST"
    latest.parent.mkdir(parents=True)
    latest.write_text("keep\n", encoding="utf-8")

    assert run(yml, "--sample", "5").exit_code == 0

    from decoy.cli.library import open_library

    assert open_library(root.resolve() / ".decoy").rows() == []
    assert latest.read_text(encoding="utf-8") == "keep\n"
    assert sorted(p.name for p in (root / "out").iterdir()) == ["pipeline"]


def test_at_c6c_no_library_still_opens_scratch(tmp_path: Path) -> None:
    root, yml = project(tmp_path)

    res = run(yml, "--sample", "5", "--no-library")

    assert res.exit_code == 0, res.output
    assert len(scratch_dirs(root)) == 1


# --- AT-C7: one folder per sample -------------------------------------------------------------


def test_at_c7_a_second_sample_takes_a_new_folder(tmp_path: Path) -> None:
    root, yml = project(tmp_path)

    assert run(yml, "--sample", "3").exit_code == 0
    first = scratch_dirs(root)
    assert run(yml, "--sample", "3").exit_code == 0
    second = scratch_dirs(root)

    assert len(first) == 1 and len(second) == 2 and set(first) < set(second)


# --- AT-C8: a failed write leaves no scratch --------------------------------------------------


def test_at_c8_a_write_failure_in_the_second_table_removes_the_folder(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    from decoy.cli.io import _delivery

    real = _delivery.write_target
    calls: list[str] = []

    def second_fails(name, *args, **kwargs):
        calls.append(str(name))
        if len(calls) == 2:
            raise OSError("disk says no")
        return real(name, *args, **kwargs)

    with mock.patch.object(_delivery, "write_target", second_fails):
        res = run(yml, "--sample", "5")

    assert res.exit_code == 3, res.output
    assert len(calls) == 2
    assert scratch_dirs(root) == []
    assert "disk says no" not in res.output


# --- AT-C11: --integrity-out is refused -------------------------------------------------------


def test_at_c11_integrity_out_is_refused_before_scratch_or_engine(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    target = tmp_path / "i.json"

    with mock.patch("decoy_engine.run_pipeline") as engine:
        res = run(yml, "--sample", "5", "--integrity-out", str(target))

    assert res.exit_code == 2, res.output
    assert "--sample and --integrity-out are mutually exclusive." in _flat(res.output)
    assert not target.exists()
    assert not engine.called
    assert scratch_dirs(root) == []


# --- AT-C12: the generate-only guidance and the saved config errors ---------------------------


def _generate_only(tmp_path: Path) -> Path:
    root, _yml = project(tmp_path)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {},
        "tables": [
            {
                "name": "gen",
                "row_count": 10,
                "generate_columns": [{"name": "k", "type": "sequence", "start": 1, "step": 1}],
            }
        ],
        "targets": {"gen": {"type": "file", "format": "csv", "path": "gen.csv"}},
    }
    path = root / "gen.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def test_at_c12_a_generate_only_pipeline_gets_the_rows_guidance(tmp_path: Path) -> None:
    yml = _generate_only(tmp_path)

    with mock.patch("decoy_engine.run_pipeline") as engine:
        res = run(yml, "--sample", "5")

    assert res.exit_code == 1, res.output
    assert (
        "--sample needs a mask table. Use --rows N to preview a generate-only pipeline."
        in _flat(res.output)
    )
    assert not engine.called
    assert scratch_dirs(yml.parent) == []


@pytest.mark.parametrize("fault", ["malformed", "unreadable"])
def test_at_c12_a_saved_config_error_is_the_ordinary_runs_error(tmp_path: Path, fault: str) -> None:
    root, yml = project(tmp_path)
    patches = [mock.patch("decoy_engine.run_pipeline")]
    if fault == "malformed":
        yml.write_text("tables: [unclosed\n  - : :\n", encoding="utf-8")
    else:
        # Permissions would not stop a root-run test, so the read error is injected.
        patches.append(
            mock.patch(
                "decoy.cli.run._flow._load_raw_config",
                side_effect=lambda path: (None, [], PermissionError("denied"), None),
            )
        )
    with contextlib.ExitStack() as stack:
        engine = stack.enter_context(patches[0])
        for extra in patches[1:]:
            stack.enter_context(extra)
        plain = run(yml)
        sampled = run(yml, "--sample", "5")

    assert sampled.exit_code == plain.exit_code != 0
    assert "mask table" not in _flat(sampled.output)
    assert _flat(sampled.output) == _flat(plain.output)
    assert not engine.called
    assert scratch_dirs(root) == []


# --- AT-C13: the gate sees the sample config --------------------------------------------------


def test_at_c13_a_database_target_lands_as_parquet_in_scratch(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["parents"] = {
        "type": "database",
        "connection": str(tmp_path / "missing.duckdb"),
        "table": "parents",
    }
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    res = run(yml, "--sample", "5")

    assert res.exit_code == 0, res.output
    (folder,) = scratch_dirs(root)
    assert (folder / "parents.parquet").is_file()
    assert not (tmp_path / "missing.duckdb").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="posix paths")
def test_at_c13_a_name_that_escapes_is_refused(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["../esc"] = cfg["targets"].pop("parents")
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    res = run(yml, "--sample", "5")

    assert res.exit_code == 1, res.output
    assert scratch_dirs(root) == []
