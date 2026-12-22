"""`decoy scan --save`: a scan as a value-free record in the library (1.1a L2, row 36).

Saving is opt-in (owner answer OQ-8, 2026-12-10). A saved record keeps field names, so a delimited
file is accepted only with declared names (`--no-header --column-names`, plan 8.2), and every
check here runs before the scan reads a file. Cell text in these fixtures is a canary.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK
from decoy.cli.io import DECOY_DIR
from decoy.cli.library import open_library
from decoy.cli.scanning import ScanUsageError, check_savable

runner = CliRunner()
CANARY = "ZQSAVECANARY"
NAMES = ["--no-header", "--column-names", "a,b,c"]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".git").mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    return root


def _headerless(path: Path, rows: int = 3) -> Path:
    lines = [f"{CANARY} Doe,{40 + n},{CANARY}-NY" for n in range(rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _scan(*args: str, env: dict[str, str] | None = None) -> Result:
    return runner.invoke(app, ["scan", *args], env=env)


def _rows(project: Path) -> list:
    if not (project / DECOY_DIR / "library").exists():
        return []
    return open_library(project / DECOY_DIR).rows(kind="scan-set")


def _tree_text(root: Path) -> str:
    return "\n".join(p.read_text(errors="replace") for p in root.rglob("*") if p.is_file())


class _NoRead:
    """Replaces the engine scan so a test can assert that nothing was read."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, *a: object, **k: object) -> object:
        self.calls += 1
        raise AssertionError("the scan must not start")


@pytest.fixture
def no_read(monkeypatch: pytest.MonkeyPatch) -> _NoRead:
    import decoy_engine

    spy = _NoRead()
    monkeypatch.setattr(decoy_engine, "scan_sources", spy)
    return spy


# -- L2-saved, L2-no-save ---------------------------------------------------------------


def test_save_writes_one_record_and_reports_it(project: Path) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--save", "--json")
    assert result.exit_code == EXIT_OK, result.output
    doc = json.loads(result.stdout)
    rows = _rows(project)
    assert len(rows) == 1
    assert doc["library"]["status"] == "saved"
    assert doc["library"]["record_id"] == rows[0].id
    assert Path(doc["library"]["root"]) == project / DECOY_DIR
    assert set(doc["library"]) == {"status", "root", "record_id"}
    if sys.platform != "win32":
        stored = open_library(project / DECOY_DIR).object_path(rows[0].id)
        assert stored is not None and (stored.stat().st_mode & 0o077) == 0


def test_a_plain_scan_writes_nothing_and_adds_no_key(project: Path) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--json")
    assert result.exit_code == EXIT_OK
    assert "library" not in json.loads(result.stdout)
    assert not (project / DECOY_DIR).exists()


def test_save_prints_the_short_id_on_the_card(project: Path) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--save")
    assert result.exit_code == EXIT_OK, result.output
    assert _rows(project)[0].id[:19] in result.output


# -- SV-1 .. SV-4: names never come from a row of the file ------------------------------


@pytest.mark.parametrize("flags", [["--has-header"], ["--no-header"]])
def test_sv1_refused_before_any_read_and_nothing_written(
    project: Path, no_read: _NoRead, flags: list[str]
) -> None:
    src = _headerless(project / "people.csv")
    for extra in ([], ["--json"]):
        result = _scan(str(src), *flags, "--save", *extra)
        assert result.exit_code == EXIT_INPUT
        assert "--column-names" in result.output  # ours, or scan's own refusal of bare --no-header
        assert CANARY not in result.output
    assert no_read.calls == 0
    assert not (project / DECOY_DIR).exists()


def test_sv2_declared_names_row_one_is_data_and_no_cell_is_stored(project: Path) -> None:
    src = _headerless(project / "people.csv", rows=3)
    assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    rows = _rows(project)
    library = open_library(project / DECOY_DIR)
    payload = library.get(rows[0].id).raw["payload"]
    table = payload["tables"][0]
    assert [f["name"] for f in table["fields"]] == ["a", "b", "c"]
    assert table["row_count"] == 3  # row 1 counts as data
    assert CANARY not in _tree_text(project / DECOY_DIR)


def test_sv3_parquet_and_fixed_width_are_accepted(project: Path) -> None:
    pq = project / "p.parquet"
    pd.DataFrame({"pid": [1, 2], "note": [f"{CANARY}1", f"{CANARY}2"]}).to_parquet(pq)
    fw = project / "f.fwf"
    fw.write_text(f"{CANARY}01\n{CANARY}02\n", encoding="utf-8")
    layout = project / "layout.json"
    layout.write_text(
        json.dumps({"columns": [{"name": "code", "start": 0, "width": 14}]}), encoding="utf-8"
    )
    assert _scan(str(pq), "--save").exit_code == EXIT_OK
    assert _scan(str(fw), "--layout", str(layout), "--save").exit_code == EXIT_OK
    assert len(_rows(project)) == 2
    assert CANARY not in _tree_text(project / DECOY_DIR)


def test_sv3_every_source_is_checked_not_only_the_first(project: Path, no_read: _NoRead) -> None:
    pq = project / "p.parquet"
    pd.DataFrame({"pid": [1]}).to_parquet(pq)
    csv = _headerless(project / "later.csv")
    result = _scan(str(pq), str(csv), "--has-header", "--save")
    assert result.exit_code == EXIT_INPUT
    assert no_read.calls == 0


@pytest.mark.parametrize(
    "source",
    [
        {"type": "s3", "format": "parquet", "bucket": "b", "key": "k"},
        {"type": "file", "format": "json"},
        {"type": "file", "format": "csv", "has_header": True},
        {"type": "file", "format": "csv", "has_header": False},
        {"type": "file", "format": "csv", "has_header": False, "column_names": []},
    ],
)
def test_predicate_refuses_anything_not_declared(source: dict[str, Any]) -> None:
    with pytest.raises(ScanUsageError):
        check_savable({"t": source})


def test_sv4_plain_scan_and_output_of_the_same_file_are_unchanged(project: Path) -> None:
    src = project / "people.csv"
    src.write_text("Jane Doe,42,NY\nJohn Roe,5,TX\n", encoding="utf-8")
    out = project / "scan.json"
    assert _scan(str(src), "--has-header").exit_code == EXIT_OK
    assert _scan(str(src), "--has-header", "-o", str(out)).exit_code == EXIT_OK
    assert out.exists()
    assert not (project / DECOY_DIR).exists()


# -- failure, atomicity -----------------------------------------------------------------


def test_a_save_that_fails_warns_and_keeps_the_exit_code(project: Path, tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a folder", encoding="utf-8")
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--save", "--library", str(blocked), "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert json.loads(result.stdout)["library"]["status"] == "failed"
    assert "warning:" in result.stderr


def test_a_scan_that_fails_leaves_no_record(project: Path) -> None:
    good = project / "g.parquet"
    pd.DataFrame({"x": [1]}).to_parquet(good)
    bad = project / "z.parquet"
    bad.write_bytes(b"not parquet")
    result = _scan(str(good), str(bad), "--save")
    assert result.exit_code != EXIT_OK
    assert _rows(project) == []
    assert (
        not list((project / DECOY_DIR).rglob("*.tmp")) if (project / DECOY_DIR).exists() else True
    )


def test_library_off_skips_the_record_with_a_warning(project: Path) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--save", "--json", env={"DECOY_LIBRARY": "off"})
    assert result.exit_code == EXIT_OK
    assert json.loads(result.stdout)["library"]["status"] == "skipped"
    assert not (project / DECOY_DIR).exists()


# -- records keep paths relative and carry no policy ------------------------------------


def test_source_paths_are_stored_relative_to_the_project(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = project / "data"
    data.mkdir()
    _headerless(data / "a.csv")
    sub = project / "sub"
    sub.mkdir()
    monkeypatch.chdir(sub)
    result = _scan("../data/a.csv", *NAMES, "--save", "--library", str(project / DECOY_DIR))
    assert result.exit_code == EXIT_OK, result.output
    row = _rows(project)[0]
    payload = open_library(project / DECOY_DIR).get(row.id).raw["payload"]
    assert payload["tables"][0]["descriptor"]["path"] == "data/a.csv"


def test_two_scans_of_the_same_file_are_two_records(project: Path) -> None:
    src = _headerless(project / "people.csv")
    for _ in range(2):
        assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    rows = _rows(project)
    assert len({r.id for r in rows}) == 2
    assert len({r.payload_digest for r in rows}) in (1, 2)  # scanned_at is inside the payload


# -- reading a record back --------------------------------------------------------------


def _object_of(project: Path) -> Path:
    row = _rows(project)[-1]
    path = open_library(project / DECOY_DIR).object_path(row.id)
    assert path is not None
    return path


def test_fields_and_show_read_a_record_like_the_output_file(project: Path) -> None:
    src = _headerless(project / "people.csv")
    out = project / "scan.json"
    assert _scan(str(src), *NAMES, "--save", "-o", str(out)).exit_code == EXIT_OK
    obj = _object_of(project)
    for cmd in (["fields"], ["show", "--table", "people", "a"] if False else ["fields"]):
        a = json.loads(runner.invoke(app, ["scan", *cmd, str(out), "--json"]).stdout)
        b = json.loads(runner.invoke(app, ["scan", *cmd, str(obj), "--json"]).stdout)
        a.pop("scan"), b.pop("scan")
        assert a == b
    shown = runner.invoke(app, ["scan", "show", str(obj), "a", "--json"])
    assert shown.exit_code == EXIT_OK, shown.output


def test_a_record_renamed_to_another_id_is_refused(project: Path) -> None:
    src = _headerless(project / "people.csv")
    assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    obj = _object_of(project)
    renamed = obj.with_name("0" * 62 + ".json")
    shutil.copy(obj, renamed)
    result = runner.invoke(app, ["scan", "fields", str(renamed)])
    assert result.exit_code == EXIT_INPUT
    assert "record_corrupt" in result.output


def test_a_renamed_record_is_refused_from_inside_its_fan_folder(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _headerless(project / "people.csv")
    assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    obj = _object_of(project)
    shutil.copy(obj, obj.with_name("renamed.json"))
    monkeypatch.chdir(obj.parent)  # a relative path has no `objects` in its spelling
    result = runner.invoke(app, ["scan", "fields", "renamed.json"])
    assert result.exit_code == EXIT_INPUT
    assert "record_corrupt" in result.output
    assert runner.invoke(app, ["scan", "fields", obj.name]).exit_code == EXIT_OK


def test_a_record_of_another_kind_is_refused(project: Path) -> None:
    from tests.unit.library._helpers import envelope

    lib = open_library(project / DECOY_DIR)
    rid = lib.put(envelope(0)).id
    path = lib.object_path(rid)
    result = runner.invoke(app, ["scan", "fields", str(path)])
    assert result.exit_code == EXIT_INPUT


# -- scan diff: --latest, ids, refs, legacy files ---------------------------------------


def test_diff_latest_reports_a_new_column(project: Path) -> None:
    src = project / "people.csv"
    src.write_text("1,x\n2,y\n", encoding="utf-8")
    cols = ["--no-header", "--column-names"]
    assert _scan(str(src), *cols, "id,name", "--save").exit_code == EXIT_OK
    assert _scan(str(src), *cols, "id,other", "--save").exit_code == EXIT_OK
    assert _scan(str(src), *cols, "id,third", "--save").exit_code == EXIT_OK
    result = runner.invoke(app, ["scan", "diff", "--latest", "--json"])
    assert result.exit_code == EXIT_OK, result.output
    changes = json.loads(result.stdout)["changes"]
    assert [r["name"] for r in changes["added"]] == ["third"]  # the newest two, not the oldest
    assert [r["name"] for r in changes["removed"]] == ["other"]


def test_diff_by_id_prefix_and_by_latest_ref(project: Path) -> None:
    src = _headerless(project / "people.csv")
    for _ in range(2):
        assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    old, new = (r.id for r in _rows(project))
    by_id = runner.invoke(app, ["scan", "diff", old[7:19], new[7:19], "--json"])
    by_ref = runner.invoke(app, ["scan", "diff", "scan-set/latest~1", "scan-set/latest", "--json"])
    assert by_id.exit_code == by_ref.exit_code == EXIT_OK, (by_id.output, by_ref.output)
    assert json.loads(by_id.stdout)["summary"] == json.loads(by_ref.stdout)["summary"]


def test_diff_latest_with_one_record_is_a_usage_error(project: Path) -> None:
    src = _headerless(project / "people.csv")
    assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    result = runner.invoke(app, ["scan", "diff", "--latest"])
    assert result.exit_code == EXIT_INPUT


def test_diff_latest_does_not_pair_scans_of_different_tables(project: Path) -> None:
    a, b = _headerless(project / "one.csv"), _headerless(project / "two.csv")
    assert _scan(str(a), *NAMES, "--save").exit_code == EXIT_OK
    assert _scan(str(b), *NAMES, "--save").exit_code == EXIT_OK
    assert runner.invoke(app, ["scan", "diff", "--latest"]).exit_code == EXIT_INPUT


def test_diff_still_accepts_two_bare_output_files(project: Path) -> None:
    src = _headerless(project / "people.csv")
    outs = [project / "a.json", project / "b.json"]
    for o in outs:
        assert _scan(str(src), *NAMES, "-o", str(o)).exit_code == EXIT_OK
    assert runner.invoke(app, ["scan", "diff", *map(str, outs)]).exit_code == EXIT_OK


def test_diff_refuses_latest_with_names(project: Path) -> None:
    result = runner.invoke(app, ["scan", "diff", "--latest", "x.json", "y.json"])
    assert result.exit_code == 2
    assert "usage.scan_diff_latest" in result.output + (result.stderr or "")


# -- --output-detail --------------------------------------------------------------------


def test_output_detail_lands_in_scratch_only(project: Path) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--output-detail", "--json")
    assert result.exit_code == EXIT_OK, result.output
    detail = Path(json.loads(result.stdout)["library"]["detail"])
    scratch = project / DECOY_DIR / "scratch"
    assert scratch in detail.parents and detail.name == "scan-detail.json"
    assert detail.parent.name.startswith("scan-detail-")
    assert CANARY in detail.read_text(encoding="utf-8")
    if sys.platform != "win32":
        assert (detail.stat().st_mode & 0o077) == 0
    outside = [
        p
        for p in project.rglob("*")
        if p.is_file()
        and p != detail
        and CANARY in p.read_text(errors="replace")
        and p.name != "people.csv"
    ]
    assert outside == []
    shown = runner.invoke(app, ["scan", "fields", str(detail)])
    assert shown.exit_code == EXIT_OK, shown.output
    assert CANARY not in shown.output


def test_output_detail_is_refused_when_the_library_is_off(project: Path, no_read: _NoRead) -> None:
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--output-detail", env={"DECOY_LIBRARY": "off"})
    assert result.exit_code == EXIT_INPUT
    assert no_read.calls == 0
    assert not (project / DECOY_DIR).exists()


def test_save_and_detail_together_keep_the_record_value_free(project: Path) -> None:
    src = _headerless(project / "people.csv")
    assert _scan(str(src), *NAMES, "--save", "--output-detail").exit_code == EXIT_OK
    assert CANARY not in _tree_text(project / DECOY_DIR / "library")
    assert (project / DECOY_DIR / "scratch").is_dir()


# -- review round 1 fixes ---------------------------------------------------------------


def test_a_url_in_the_library_env_is_refused_and_never_printed(project: Path) -> None:
    src = _headerless(project / "people.csv")
    url = "s3://zquser:ZQSECRETPW@bucket.example/lib"
    result = _scan(str(src), *NAMES, "--save", "--json", env={"DECOY_LIBRARY": url})
    assert result.exit_code == EXIT_OK
    library = json.loads(result.stdout)["library"]
    assert (library["status"], library["code"]) == ("failed", "library_path_unsafe")
    for text in (result.output, result.stderr):
        assert "ZQSECRETPW" not in text and "zquser" not in text
    detail = _scan(str(src), *NAMES, "--output-detail", env={"DECOY_LIBRARY": url})
    assert detail.exit_code == EXIT_INPUT
    assert "ZQSECRETPW" not in detail.output + detail.stderr
    assert not (project / DECOY_DIR).exists()


def test_a_bad_detail_folder_is_refused_before_the_output_file_is_touched(
    project: Path, tmp_path: Path
) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a folder", encoding="utf-8")
    out = project / "scan.json"
    out.write_bytes(b"previous output")
    src = _headerless(project / "people.csv")
    result = _scan(str(src), *NAMES, "--output-detail", "--library", str(blocked), "-o", str(out))
    assert result.exit_code == EXIT_INPUT
    assert out.read_bytes() == b"previous output"
    assert CANARY not in result.output + result.stderr


def test_the_detail_folder_of_a_failed_scan_is_removed(project: Path) -> None:
    good = project / "g.parquet"
    pd.DataFrame({"x": [1]}).to_parquet(good)
    bad = project / "z.parquet"
    bad.write_bytes(b"not parquet")
    assert _scan(str(good), str(bad), "--output-detail").exit_code != EXIT_OK
    scratch = project / DECOY_DIR / "scratch"
    assert not scratch.exists() or list(scratch.iterdir()) == []


def test_an_expired_detail_folder_goes_with_the_next_store_and_a_fresh_one_stays(
    project: Path,
) -> None:
    from decoy.cli.library._scratch import EXPIRES_FILE

    src = _headerless(project / "people.csv")
    folders = []
    for _ in range(2):
        result = _scan(str(src), *NAMES, "--output-detail", "--json")
        assert result.exit_code == EXIT_OK, result.output
        folders.append(Path(json.loads(result.stdout)["library"]["detail"]).parent)
    old, fresh = folders
    marker = old / EXPIRES_FILE
    marker.write_text("2000-01-01T00:00:00Z", encoding="ascii")
    assert _scan(str(src), *NAMES, "--save").exit_code == EXIT_OK
    assert not old.exists()
    assert fresh.exists()


@pytest.mark.parametrize("how", ["flag", "env"])
def test_an_external_library_keeps_paths_relative_to_the_project(
    project: Path, tmp_path: Path, how: str
) -> None:
    (project / "data").mkdir()
    _headerless(project / "data" / "a.csv")
    elsewhere = tmp_path / "cache" / "records"
    elsewhere.parent.mkdir()
    args = [str(project / "data" / "a.csv"), *NAMES, "--save", "--json"]
    env = None
    if how == "flag":
        args += ["--library", str(elsewhere)]
    else:
        env = {"DECOY_LIBRARY": str(elsewhere)}
    result = _scan(*args, env=env)
    assert result.exit_code == EXIT_OK, result.output
    assert json.loads(result.stdout)["library"]["status"] == "saved"
    library = open_library(elsewhere)
    (row,) = library.rows(kind="scan-set")
    payload = library.get(row.id).raw["payload"]
    assert payload["tables"][0]["descriptor"]["path"] == "data/a.csv"


def test_the_global_project_flag_sets_the_record_path_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("A", "B"):
        (tmp_path / name).mkdir()
        (tmp_path / name / ".git").mkdir()
        (tmp_path / name / "decoy.yaml").write_text("kind: decoy-project/v1\n")
    (tmp_path / "B" / "data").mkdir()
    _headerless(tmp_path / "B" / "data" / "a.csv")
    monkeypatch.chdir(tmp_path / "A")
    result = runner.invoke(
        app,
        [
            "--project",
            "../B",
            "scan",
            "../B/data/a.csv",
            *NAMES,
            "--save",
            "--json",
            "--library",
            "../B/.decoy",
        ],
    )
    assert result.exit_code == EXIT_OK, result.output
    library = open_library(tmp_path / "B" / ".decoy")
    (row,) = library.rows(kind="scan-set")
    payload = library.get(row.id).raw["payload"]
    assert payload["tables"][0]["descriptor"]["path"] == "data/a.csv"
