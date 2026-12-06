"""Leftover-scratch notice in `decoy doctor` and at the start of `decoy run` (F25 C-OR1).

A dead arena is made by a real child process that opens `ScratchArena.fresh()`, writes a file
named and filled with a sentinel, and is killed with SIGKILL. A live arena is the same child
left paused. Each test points TMPDIR at a fresh folder, so the engine's scratch root is private
to the test. The notice is read-only: it counts, it never removes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = [
    pytest.mark.usefixtures("mask_secret"),
    pytest.mark.skipif(sys.platform == "win32", reason="the sweep is empty on win32"),
]

runner = CliRunner()

SENTINEL = "SCRATCH-LEFTOVER-SENTINEL-7731"
_CLEAN = SimpleNamespace(dead=0, unchecked=False)

_CHILD = textwrap.dedent(
    f"""
    import os, sys
    from decoy_engine.fileaccess import ScratchArena

    arena = ScratchArena.fresh()
    fd = arena.create_file("{SENTINEL}.dat")
    os.write(fd, b"{SENTINEL}")
    os.close(fd)
    print("ready", flush=True)
    # Always wait here. A child that ran off the end would exit normally and clean its arena up
    # itself, racing the SIGKILL the dead-arena helper sends.
    sys.stdin.readline()
    if len(sys.argv) > 1 and sys.argv[1] == "pause":
        fd = arena.create_file("second.dat")
        os.write(fd, b"later")
        os.close(fd)
    """
)


@pytest.fixture
def root(private_scratch_root: Path) -> Path:
    """The folder the autouse fixture already made the engine's scratch root."""
    return private_scratch_root


def _child(root: Path, *args: str) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, *args],
        env={**os.environ, "TMPDIR": str(root)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "ready"
    return proc


def _dead_arena(root: Path) -> None:
    proc = _child(root)
    proc.kill()
    proc.wait()


def _arena_names(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir() if p.name.startswith("decoy-arena-v1-"))


def _inodes(root: Path) -> dict[str, int]:
    found: dict[str, int] = {}
    for base, dirs, files in os.walk(root):
        for name in dirs + files:
            path = Path(base) / name
            found[str(path.relative_to(root))] = os.lstat(path).st_ino
    return found


def _doctor_scratch(args: list[str] | None = None) -> tuple[Result, dict[str, str]]:
    result = runner.invoke(app, ["doctor", "--json", *(args or [])])
    payload = json.loads(result.stdout)
    rows = [c for c in payload["checks"] if c["name"] == "scratch"]
    assert len(rows) == 1, payload["checks"]
    return result, rows[0]


def _pipeline(tmp_path: Path, name: str) -> Path:
    work = tmp_path / name
    work.mkdir()
    (work / "in.csv").write_text("id,name\nA1,Alice\nA2,Bob\n", encoding="utf-8")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": csv_source(work / "in.csv")},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "name", "strategy": "hash", "namespace": "name_ns"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(work / "out.csv")}},
    }
    path = work / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


_VOLATILE = re.compile(r"(time|_at$|elapsed|duration|run_id|invocation|seconds|_ms$|started)")


def _stable(node: object) -> object:
    if isinstance(node, dict):
        return {k: _stable(v) for k, v in node.items() if not _VOLATILE.search(k)}
    if isinstance(node, list):
        return [_stable(v) for v in node]
    if isinstance(node, str):
        # Library digests cover timestamps, so two runs never share them.
        return re.sub(r"sha256:[0-9a-f]{64}", "sha256:<digest>", node)
    return node


def _envelope(result: Result, work: Path) -> object:
    return _stable(json.loads(result.stdout.replace(str(work), "<work>")))


def _notice_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if "leftover scratch" in line]


# --- doctor -------------------------------------------------------------------------------


def test_doctor_counts_a_dead_arena(root: Path):  # AT-R1
    _dead_arena(root)
    result, row = _doctor_scratch()
    assert result.exit_code == 0
    assert row["kind"] == "soft"
    assert row["status"] == "warn"
    assert "1 leftover scratch folder(s)" in row["note"]
    assert "under the temp folder" in row["note"]
    assert "may hold source data" in row["note"]


def test_doctor_clean_root_passes(root: Path):  # AT-R2
    result, row = _doctor_scratch()
    assert result.exit_code == 0
    assert (row["status"], row["note"]) == ("pass", "no leftover scratch")


def test_live_arena_is_not_leftover(root: Path):  # AT-R3
    proc = _child(root, "pause")
    try:
        result, row = _doctor_scratch()
        assert result.exit_code == 0
        assert row["status"] == "pass"
        # The check took no lock the child needs: it can still write in its arena and exit 0.
        assert proc.stdin is not None
        proc.stdin.write("go\n")
        proc.stdin.flush()
        assert proc.wait(timeout=30) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_unusable_root_is_unchecked(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):  # AT-R6 (doctor half)
    a_file = tmp_path / "not-a-folder"
    a_file.write_text("x", encoding="utf-8")
    monkeypatch.setenv("TMPDIR", str(a_file))
    result, row = _doctor_scratch()
    assert result.exit_code == 0
    assert (row["status"], row["note"]) == ("warn", "scratch folder could not be checked")


def test_strict_policy_is_unchecked(root: Path, monkeypatch: pytest.MonkeyPatch):  # AT-R6b
    from decoy_engine.fileaccess import FileAccessUnavailable

    def refuse(*, apply: bool):
        raise FileAccessUnavailable("strict policy")

    monkeypatch.setattr("decoy_engine.fileaccess.sweep_scratch", refuse)
    result, row = _doctor_scratch()
    assert result.exit_code == 0
    assert (row["status"], row["note"]) == ("warn", "scratch folder could not be checked")


def test_only_eligible_counts(monkeypatch: pytest.MonkeyPatch):  # AT-R7
    from decoy_engine.fileaccess import ReclaimReport

    from decoy.cli.io import leftover_scratch

    def report(**counts: int):
        monkeypatch.setattr(
            "decoy_engine.fileaccess.sweep_scratch", lambda *, apply: ReclaimReport(**counts)
        )
        return leftover_scratch()

    others = report(live=2, foreign=1, unproven=1, kept=1, lock_unavailable=1)
    assert (others.dead, others.unchecked) == (0, False)
    assert report(scope_unavailable=1).unchecked is True
    assert report().dead == 0
    assert report(eligible=3, live=1).dead == 3


# --- run start ------------------------------------------------------------------------------


def test_run_prints_one_line_and_changes_nothing_else(root: Path, tmp_path: Path):  # AT-R4
    clean_cfg = _pipeline(tmp_path, "clean")
    clean = runner.invoke(app, ["run", str(clean_cfg), "--json"])
    assert clean.exit_code == 0, clean.output
    assert _notice_lines(clean.stderr) == []

    _dead_arena(root)
    dead_cfg = _pipeline(tmp_path, "dead")
    dead = runner.invoke(app, ["run", str(dead_cfg), "--json"])
    assert dead.exit_code == 0, dead.output
    assert _envelope(dead, tmp_path / "dead") == _envelope(clean, tmp_path / "clean")
    # `--json` is how `run --all` starts its children, so it carries no notice of its own.
    assert _notice_lines(dead.stderr) == []

    shown = runner.invoke(app, ["run", str(_pipeline(tmp_path, "shown"))])
    assert shown.exit_code == 0, shown.output
    lines = _notice_lines(shown.stderr)
    assert len(lines) == 1
    assert lines[0].startswith("warning:")
    assert "1 leftover scratch folder(s)" in lines[0]
    assert "decoy doctor" in lines[0]
    clean_out = (tmp_path / "clean" / "out.csv").read_bytes()
    assert (tmp_path / "shown" / "out.csv").read_bytes() == clean_out


def test_run_quiet_prints_no_line(root: Path, tmp_path: Path):  # AT-R4 (quiet)
    _dead_arena(root)
    result = runner.invoke(app, ["run", str(_pipeline(tmp_path, "q")), "--quiet"])
    assert result.exit_code == 0, result.output
    assert _notice_lines(result.stderr) == []


def test_notice_is_value_free(root: Path, tmp_path: Path):  # AT-R8
    _dead_arena(root)
    (arena,) = _arena_names(root)
    doctor = runner.invoke(app, ["doctor", "--json"])
    run = runner.invoke(app, ["run", str(_pipeline(tmp_path, "v"))])
    for text in (doctor.stdout, doctor.stderr, run.stdout, run.stderr):
        assert SENTINEL not in text
        assert arena not in text
    assert "decoy-arena" not in run.stderr
    assert "rm " not in run.stderr


def test_preview_changes_nothing(root: Path, tmp_path: Path):  # AT-R5
    _dead_arena(root)
    before = _inodes(root)
    assert len(before) >= 3  # arena, marker, sentinel file
    _doctor_scratch()
    runner.invoke(app, ["run", str(_pipeline(tmp_path, "p")), "--json"])
    assert _inodes(root) == before


def test_unusable_root_run_matches_base(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):  # AT-R6 (run half)
    a_file = tmp_path / "not-a-folder"
    a_file.write_text("x", encoding="utf-8")
    monkeypatch.setenv("TMPDIR", str(a_file))
    cfg = _pipeline(tmp_path, "u")
    with_helper = runner.invoke(app, ["run", str(cfg), "--json"])
    monkeypatch.setattr("decoy.cli.run._flow.leftover_scratch", lambda: _CLEAN)
    base = runner.invoke(app, ["run", str(cfg), "--json"])
    assert with_helper.exit_code == base.exit_code
    assert _envelope(with_helper, tmp_path / "u") == _envelope(base, tmp_path / "u")
    assert _notice_lines(with_helper.stderr) == []


def test_strict_policy_run_matches_base(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):  # AT-R6b (run half)
    from decoy_engine.fileaccess import FileAccessUnavailable

    def refuse(*, apply: bool):
        raise FileAccessUnavailable("strict policy")

    cfg = _pipeline(tmp_path, "s")
    monkeypatch.setattr("decoy_engine.fileaccess.sweep_scratch", refuse)
    with_helper = runner.invoke(app, ["run", str(cfg), "--json"])
    monkeypatch.setattr("decoy.cli.run._flow.leftover_scratch", lambda: _CLEAN)
    base = runner.invoke(app, ["run", str(cfg), "--json"])
    assert with_helper.exit_code == base.exit_code
    assert _envelope(with_helper, tmp_path / "s") == _envelope(base, tmp_path / "s")
    assert _notice_lines(with_helper.stderr) == []
    assert "could not be checked" not in with_helper.stderr


# --- run --all ------------------------------------------------------------------------------


def _two_pipeline_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    for name in ("one", "two"):
        src = root / "data" / f"{name}.csv"
        src.parent.mkdir(exist_ok=True)
        src.write_text("email\na@example.com\nb@example.com\n", encoding="utf-8")
        cfg = {
            "version": 2,
            "global_settings": {"seed": 3},
            "sources": {"a": csv_source(src)},
            "tables": [{"name": "a", "columns": [{"name": "email", "strategy": "redact"}]}],
            "targets": {"a": {"type": "file", "format": "csv", "path": "masked.csv"}},
        }
        path = root / "pipelines" / name / "pipeline.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root


@pytest.mark.parametrize(("extra", "expected"), [([], 1), (["--quiet"], 0)])
def test_run_all_notice_is_shown_at_most_once(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    extra: list[str],
    expected: int,
):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    project = _two_pipeline_project(tmp_path)
    _dead_arena(root)
    capfd.readouterr()
    result = runner.invoke(app, ["--project", str(project), "run", "--all", "--no-native", *extra])
    assert result.exit_code == 0, (result.output, capfd.readouterr().err)
    # The children are real processes: their stderr is the real one, the parent's is captured.
    seen = capfd.readouterr().err + result.stderr
    assert len(_notice_lines(seen)) == expected
