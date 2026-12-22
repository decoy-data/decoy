"""A failed run names the project and pipeline folder of its files by lookup, or by exact path.

Rules consulted: universal, testing, cross-cutting-concerns.

The project root and the `out/<pipeline>/` folder come from operands (a flag, the environment,
the config path) unless the run chose them itself: a root found by a walk from the working folder
and a pipeline name the config declares. Each case fails a run after its first file published,
names every operand after a marker, and resolves the document's lookup to the exact folder that
holds the file. The one case with no operand in the path shows the absolute folder.
"""

from __future__ import annotations

import errno
import json
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.io import pipeline_name_for
from tests.csv_sources import csv_source

MARKER = "f31marker"
runner = CliRunner()


def _config(where: Path, *, name: str | None = None) -> dict:
    where.mkdir(parents=True, exist_ok=True)
    src = where / "in.csv"
    pd.DataFrame({"code": ["a1", "b2"]}).to_csv(src, index=False)
    cfg: dict = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "masked.csv"}},
    }
    if name is not None:
        cfg["name"] = name
    return cfg


def _write(path: Path, cfg: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    return root


def _fail_after_publishing(monkeypatch) -> None:
    """End the run after `masked.csv` is in its folder: the directory sync fails."""
    from decoy import _atomic
    from decoy.cli.io import _pointer

    # A project run folder on a host without the engine's lock keeps what it published.
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    real = _atomic.fsync_directory

    def sync(directory: Path) -> None:
        if (directory / "masked.csv").exists():
            raise OSError(errno.EIO, "sync went away")
        real(directory)

    monkeypatch.setattr(_atomic, "fsync_directory", sync)


def _run(monkeypatch, argv: list[str], cwd: Path, *, root: Path | None = None):
    """Run `argv` from `cwd` under the optional root `--project`, which the command takes first."""
    _fail_after_publishing(monkeypatch)
    monkeypatch.chdir(cwd)
    flag = [] if root is None else ["--project", str(root)]
    result = runner.invoke(app, [*flag, "run", *argv, "--json"])
    assert result.exit_code != 0, result.output
    return result, json.loads(result.stdout)


def _absent(result, body: dict) -> None:
    for text in (result.stdout, result.stderr, json.dumps(body["outputs"])):
        assert MARKER not in text.lower()


def _held(folder: Path) -> None:
    """The folder a lookup resolved to holds the file the run published."""
    assert (folder / "masked.csv").read_text(encoding="utf-8").splitlines()[0] == '"code"'


# -- a root named by a flag or the environment -------------------------------------------------


def test_a_flag_root_is_a_lookup_that_resolves_to_the_run_folder(
    tmp_path: Path, monkeypatch
) -> None:
    root = _project(tmp_path / f"{MARKER}_flag")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result, body = _run(monkeypatch, ["orders"], elsewhere, root=root)
    _absent(result, body)
    where = body["output_location"]
    assert where == {
        "kind": "run_folder",
        "run_id": where["run_id"],
        "project": "flag",
        "pipeline": "member_name",
    }
    assert "output_dir" not in body
    # The flag value, then `out/<the member token>/<allocated id>`.
    _held(root / "out" / "orders" / where["run_id"])


def test_an_environment_root_is_a_lookup_that_resolves_to_the_run_folder(
    tmp_path: Path, monkeypatch
) -> None:
    root = _project(tmp_path / f"{MARKER}_env")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("DECOY_PROJECT", str(root))
    result, body = _run(monkeypatch, ["orders"], elsewhere)
    _absent(result, body)
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("env", "member_name")
    assert "output_dir" not in body
    _held(root / "out" / "orders" / where["run_id"])


# -- a root found by walking from the working folder ---------------------------------------------


def test_a_discovered_marker_by_name_is_a_lookup(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path / f"{MARKER}_found")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    deep = root / "pipelines"
    result, body = _run(monkeypatch, ["orders"], deep)
    _absent(result, body)
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("cwd_marker", "member_name")
    # Resolved by the same walk from the working folder it began at.
    _held(root / "out" / "orders" / where["run_id"])


def test_a_path_selected_member_is_named_from_the_config_path(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path / f"{MARKER}_member")
    cfg = _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result, body = _run(monkeypatch, [str(cfg)], elsewhere)
    _absent(result, body)
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("config_dir_marker", "member_path")
    assert "output_dir" not in body
    _held(root / "out" / "orders" / where["run_id"])


# -- no marker: the working folder is the project -----------------------------------------------


def test_a_declared_name_in_a_markerless_working_folder_shows_the_exact_folder(
    tmp_path: Path, monkeypatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    _write(work / f"{MARKER}.yaml", _config(work, name="sales_demo"))
    result, body = _run(monkeypatch, [f"{MARKER}.yaml"], work)
    assert MARKER not in result.stderr.lower() and MARKER not in json.dumps(body["outputs"])
    assert "output_location" not in body
    folder = Path(body["output_dir"])
    assert folder.parent == (work / "out" / "sales_demo").resolve()
    _held(folder)


def test_a_declared_name_given_by_a_path_with_a_folder_has_no_exact_folder(
    tmp_path: Path, monkeypatch
) -> None:
    holder = tmp_path / f"{MARKER}_dir"
    cfg = _write(holder / "p.yaml", _config(holder, name="sales_demo"))
    work = tmp_path / "work"
    work.mkdir()
    result, body = _run(monkeypatch, [str(cfg)], work)
    _absent(result, body)
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("config_dir_fallback", "declared")
    assert "output_dir" not in body
    _held(holder / "out" / "sales_demo" / where["run_id"])


def test_an_unnamed_stem_is_a_lookup_even_in_the_working_folder(
    tmp_path: Path, monkeypatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    _write(work / f"{MARKER}.yaml", _config(work))
    result, body = _run(monkeypatch, [f"{MARKER}.yaml"], work)
    assert MARKER not in result.stderr.lower() and MARKER not in json.dumps(body["outputs"])
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("cwd_fallback", "stem")
    assert "output_dir" not in body
    # The stem branch: the file stem as it is.
    _held(work / "out" / f"{MARKER}" / where["run_id"])


def test_a_changed_slug_takes_the_hash_branch_and_resolves_by_the_same_function(
    tmp_path: Path, monkeypatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    cfg = _write(work / f"{MARKER} cfg.yaml", _config(work))
    result, body = _run(monkeypatch, [cfg.name], work)
    assert MARKER not in result.stderr.lower() and MARKER not in json.dumps(body["outputs"])
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("cwd_fallback", "hash")
    assert "output_dir" not in body
    # The hashed name from the project root and the config's project-relative path.
    name = pipeline_name_for(work.resolve(), cfg.resolve(), None).name
    _held(work / "out" / name / where["run_id"])


def test_a_declared_name_under_a_flag_root_is_still_a_lookup(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path / f"{MARKER}_root")
    cfg = _write(root / "p.yaml", _config(root, name="sales_demo"))
    work = tmp_path / "work"
    work.mkdir()
    result, body = _run(monkeypatch, [str(cfg)], work, root=root)
    _absent(result, body)
    where = body["output_location"]
    assert (where["project"], where["pipeline"]) == ("flag", "declared")
    assert "output_dir" not in body
    _held(root / "out" / "sales_demo" / where["run_id"])
